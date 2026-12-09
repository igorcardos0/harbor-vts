"""Fixtures for the integration tests: a real PostGIS container with the real migrations."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from testcontainers.community.postgres import PostgresContainer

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
    """The DSN of a database with empty tables (partitions are kept)."""
    conn = await asyncpg.connect(postgres_dsn)
    try:
        await conn.execute("TRUNCATE alerts, vessel_last_position, positions, vessels CASCADE")
    finally:
        await conn.close()
    yield postgres_dsn


@pytest.fixture
async def store(clean_db: str) -> AsyncIterator[Store]:
    store = await Store.connect(clean_db)
    yield store
    await store.close()
