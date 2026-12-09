"""API test fixtures: the real app, a real PostGIS (root conftest), tokens via /auth/login."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from api_support import Data, auth, make_settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from harbor_api.app import create_app
from harbor_api.db import make_engine
from harbor_api.live import LiveHub
from harbor_api.seed import DEV_PASSWORD, seed_users


@pytest.fixture
async def engine(postgres_dsn: str) -> AsyncIterator[AsyncEngine]:
    """An engine on an empty database with the partitions of yesterday..tomorrow."""
    url = postgres_dsn.replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = make_engine(url)
    today = datetime.now(UTC).date()
    async with engine.begin() as conn:
        await conn.execute(
            text("TRUNCATE alerts, zones, users, vessel_last_position, positions, vessels CASCADE")
        )
        for child in (await conn.execute(text(
            "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
            "WHERE i.inhparent = 'positions'::regclass"
        ))).scalars().all():  # fmt: skip
            await conn.execute(text(f"DROP TABLE {child}"))
        for offset in (-1, 0, 1):
            await _partition(conn, today + timedelta(days=offset))
    yield engine
    await engine.dispose()


async def _partition(conn: Any, day: date) -> None:
    start = datetime(day.year, day.month, day.day, tzinfo=UTC)
    await conn.execute(
        text(
            f"CREATE TABLE positions_{day:%Y%m%d} PARTITION OF positions "
            f"FOR VALUES FROM ('{start.isoformat()}') "
            f"TO ('{(start + timedelta(days=1)).isoformat()}')"
        )
    )


@pytest.fixture
def hub() -> LiveHub:
    return LiveHub()


@pytest.fixture
async def client(engine: AsyncEngine, hub: LiveHub) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(make_settings(), engine=engine, hub=hub, start_feed=False)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


@pytest.fixture
async def tokens(client: httpx.AsyncClient, engine: AsyncEngine) -> dict[str, str]:
    """One valid token per role, obtained through the real login route."""
    await seed_users(engine)
    result: dict[str, str] = {}
    for role in ("viewer", "operator", "admin"):
        response = await client.post(
            "/auth/login", json={"email": f"{role}@harbor.local", "password": DEV_PASSWORD}
        )
        assert response.status_code == 200, response.text
        result[role] = response.json()["access_token"]
    return result


@pytest.fixture
def viewer(tokens: dict[str, str]) -> dict[str, str]:
    return auth(tokens["viewer"])


@pytest.fixture
def operator(tokens: dict[str, str]) -> dict[str, str]:
    return auth(tokens["operator"])


@pytest.fixture
def admin(tokens: dict[str, str]) -> dict[str, str]:
    return auth(tokens["admin"])


@pytest.fixture
def data(engine: AsyncEngine) -> Data:
    return Data(engine)
