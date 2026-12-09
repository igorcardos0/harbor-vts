"""Processor integration fixtures. The PostGIS and Kafka containers come from the root conftest."""

from __future__ import annotations

import asyncio
import socket
import uuid
from collections.abc import AsyncIterator
from datetime import date
from urllib.parse import urlparse

import asyncpg
import pytest
from aiokafka.admin import AIOKafkaAdminClient, NewTopic

from harbor_processor.partitions import drop_expired
from harbor_processor.service import Topics
from harbor_processor.store import Store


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


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
