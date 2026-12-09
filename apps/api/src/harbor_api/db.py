"""Database access: one async engine per app, plain SQL (the schema is hand-written PostGIS)."""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine


def make_engine(url: str) -> AsyncEngine:
    # pool_pre_ping: a connection that died while idle (database restart) is replaced
    # transparently instead of failing the first request after the outage.
    return create_async_engine(url, pool_size=10, max_overflow=5, pool_pre_ping=True)


async def get_conn(request: Request) -> AsyncIterator[AsyncConnection]:
    """A connection in a transaction: committed when the route returns, rolled back on error."""
    engine: AsyncEngine = request.app.state.engine
    async with engine.begin() as conn:
        yield conn
