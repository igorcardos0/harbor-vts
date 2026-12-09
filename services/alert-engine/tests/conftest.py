"""Alert engine integration fixtures. The containers come from the root conftest."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import asyncpg
import pytest
from aiokafka.admin import AIOKafkaAdminClient, NewTopic

from harbor_alerts.store import Store


@pytest.fixture
async def clean_db(postgres_dsn: str) -> AsyncIterator[str]:
    conn = await asyncpg.connect(postgres_dsn)
    try:
        await conn.execute("TRUNCATE alerts, zones CASCADE")
    finally:
        await conn.close()
    yield postgres_dsn


@pytest.fixture
async def store(clean_db: str) -> AsyncIterator[Store]:
    store = await Store.connect(clean_db)
    yield store
    await store.close()


@pytest.fixture
async def topics(kafka_bootstrap: str) -> tuple[str, str]:
    """Unique (positions, alerts) topics for one test."""
    suffix = uuid.uuid4().hex[:8]
    names = (f"test.position.{suffix}", f"test.alert.{suffix}")
    admin = AIOKafkaAdminClient(bootstrap_servers=kafka_bootstrap)
    await admin.start()
    try:
        await admin.create_topics(
            [NewTopic(n, num_partitions=1, replication_factor=1) for n in names]
        )
    finally:
        await admin.close()
    return names
