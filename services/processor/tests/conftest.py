"""Processor integration fixtures. The PostGIS and Kafka containers come from the root conftest."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import date
from urllib.parse import urlparse

import asyncpg
import pytest
from aiokafka.admin import AIOKafkaAdminClient, NewTopic
from processor_support import TcpProxy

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


@pytest.fixture
async def db_proxy(postgres_dsn: str) -> AsyncIterator[TcpProxy]:
    parsed = urlparse(postgres_dsn)
    proxy = TcpProxy(parsed.hostname or "localhost", parsed.port or 5432)
    await proxy.start()
    yield proxy
    await proxy.stop()
