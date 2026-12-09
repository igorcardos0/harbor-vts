"""Fixtures for the integration tests: a real PostGIS container with the real migrations."""

from __future__ import annotations

import asyncio
import os
import shutil
import socket
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import asyncpg
import pytest
from aiokafka.admin import AIOKafkaAdminClient, NewTopic
from alembic import command
from alembic.config import Config
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.container import DockerContainer
from testcontainers.core.waiting_utils import wait_for_logs

from harbor_processor.partitions import drop_expired
from harbor_processor.service import Topics
from harbor_processor.store import Store

ROOT = Path(__file__).resolve().parents[3]
POSTGIS_IMAGE = "postgis/postgis:16-3.4"  # same image as infra/docker-compose.yml

# Ryuk is testcontainers' cleanup sidecar; it needs one more image pull and is not needed here:
# the session fixture below stops its own containers.
os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if _docker_available():
        return
    skip = pytest.mark.skip(reason="Docker is not available")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def postgres_dsn() -> Iterator[str]:
    """PostGIS with the project's Alembic migrations applied (started once per test session)."""
    with PostgresContainer(
        POSTGIS_IMAGE, username="harbor", password="harbor", dbname="harbor"
    ) as pg:
        host, port = pg.get_container_host_ip(), pg.get_exposed_port(5432)
        config = Config(str(ROOT / "apps/api/alembic.ini"))
        config.set_main_option("script_location", str(ROOT / "apps/api/migrations"))
        config.set_main_option(
            "sqlalchemy.url", f"postgresql+asyncpg://harbor:harbor@{host}:{port}/harbor"
        )
        command.upgrade(config, "head")
        yield f"postgresql://harbor:harbor@{host}:{port}/harbor"


@pytest.fixture
async def clean_db(postgres_dsn: str) -> AsyncIterator[str]:
    """The DSN of a database with empty tables and no partitions: each test creates the
    partitions it needs, so one test's partitions cannot change another's result."""
    conn = await asyncpg.connect(postgres_dsn)
    try:
        await conn.execute("TRUNCATE alerts, vessel_last_position, positions, vessels CASCADE")
        await drop_expired(conn, date(2100, 1, 1), keep_days=0)  # every partition
    finally:
        await conn.close()
    yield postgres_dsn


@pytest.fixture
async def store(clean_db: str) -> AsyncIterator[Store]:
    store = await Store.connect(clean_db)
    yield store
    await store.close()


# -- Kafka -----------------------------------------------------------------------------------

KAFKA_IMAGE = "apache/kafka:3.9.0"  # same image as infra/docker-compose.yml


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="session")
def kafka_bootstrap() -> Iterator[str]:
    """A single-node KRaft broker. The advertised address must equal the address the host uses,
    so the container binds the same port number on both sides."""
    port = _free_port()
    container = (
        DockerContainer(KAFKA_IMAGE)
        .with_bind_ports(port, port)
        .with_env("KAFKA_NODE_ID", "1")
        .with_env("KAFKA_PROCESS_ROLES", "broker,controller")
        .with_env("KAFKA_LISTENERS", f"PLAINTEXT://:{port},CONTROLLER://:9093")
        .with_env("KAFKA_ADVERTISED_LISTENERS", f"PLAINTEXT://localhost:{port}")
        .with_env(
            "KAFKA_LISTENER_SECURITY_PROTOCOL_MAP", "CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT"
        )
        .with_env("KAFKA_CONTROLLER_QUORUM_VOTERS", "1@localhost:9093")
        .with_env("KAFKA_CONTROLLER_LISTENER_NAMES", "CONTROLLER")
        .with_env("KAFKA_INTER_BROKER_LISTENER_NAME", "PLAINTEXT")
        .with_env("KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR", "1")
        .with_env("KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR", "1")
        .with_env("KAFKA_TRANSACTION_STATE_LOG_MIN_ISR", "1")
        .with_env("KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS", "0")
    )
    with container:
        wait_for_logs(container, "Kafka Server started", timeout=90)
        yield f"localhost:{port}"


@pytest.fixture
async def topics(kafka_bootstrap: str) -> Topics:
    """Fresh, uniquely named topics for one test (3 partitions, like production's 6 in spirit)."""
    names = Topics.with_suffix(uuid.uuid4().hex[:8])
    admin = AIOKafkaAdminClient(bootstrap_servers=kafka_bootstrap)
    await admin.start()
    try:
        await admin.create_topics(
            [
                NewTopic(names.raw, num_partitions=3, replication_factor=1),
                NewTopic(names.dlq, num_partitions=1, replication_factor=1),
                NewTopic(names.position, num_partitions=3, replication_factor=1),
                NewTopic(names.static, num_partitions=3, replication_factor=1),
            ]
        )
    finally:
        await admin.close()
    return names


# -- A TCP proxy that can be switched off, to simulate the database going down ------------------


class TcpProxy:
    """Forwards a local port to the database. `stop()` closes the listener and every open
    connection, so clients see "connection refused" / "connection reset": a real outage."""

    def __init__(self, target_host: str, target_port: int) -> None:
        self.port = _free_port()
        self._target = (target_host, target_port)
        self._server: asyncio.Server | None = None
        self._pipes: set[asyncio.StreamWriter] = set()

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", self.port)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
        # Close the open connections BEFORE wait_closed(): since Python 3.12 it waits for them,
        # and they would never end on their own.
        for writer in list(self._pipes):
            writer.close()
        self._pipes.clear()
        if self._server is not None:
            await asyncio.wait_for(self._server.wait_closed(), timeout=5)
            self._server = None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            up_reader, up_writer = await asyncio.open_connection(*self._target)
        except OSError:
            writer.close()
            return
        self._pipes |= {writer, up_writer}

        async def pipe(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
            try:
                while data := await src.read(65536):
                    dst.write(data)
                    await dst.drain()
            except (ConnectionError, asyncio.CancelledError):
                pass
            finally:
                dst.close()

        await asyncio.gather(pipe(reader, up_writer), pipe(up_reader, writer))


@pytest.fixture
async def db_proxy(postgres_dsn: str) -> AsyncIterator[TcpProxy]:
    parsed = urlparse(postgres_dsn)
    proxy = TcpProxy(parsed.hostname or "localhost", parsed.port or 5432)
    await proxy.start()
    yield proxy
    await proxy.stop()
