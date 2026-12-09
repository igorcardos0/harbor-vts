"""Helpers shared by the API tests (kept out of conftest.py so the name cannot clash)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from harbor_common.settings import Settings

TEST_SECRET = "test-secret-with-enough-length-for-hs256"


def make_settings(db_url: str = "postgresql+asyncpg://x:x@localhost:1/x") -> Settings:
    return Settings(  # type: ignore[call-arg]
        database_url=db_url, jwt_secret=SecretStr(TEST_SECRET), ws_flush_ms=50, _env_file=None
    )


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class Data:
    """Helpers to put vessels and positions in the database."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def vessel(self, mmsi: int, **fields: Any) -> None:
        columns = {"mmsi": mmsi, **fields}
        names = ", ".join(columns)
        marks = ", ".join(f":{k}" for k in columns)
        async with self.engine.begin() as conn:
            await conn.execute(text(f"INSERT INTO vessels ({names}) VALUES ({marks})"), columns)

    async def last(
        self, mmsi: int, lat: float, lon: float, *, ago_s: int = 5, sog: float = 10.0, hdg: int = 90
    ) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                text(
                    """INSERT INTO vessel_last_position
                       (mmsi, ts, geom, sog_kn, cog_deg, heading_deg, nav_status, source)
                    VALUES (:m, now() - make_interval(secs => :ago),
                            ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography,
                            :sog, 88.0, :hdg, 0, 'simulator')"""
                ),
                {"m": mmsi, "lat": lat, "lon": lon, "ago": ago_s, "sog": sog, "hdg": hdg},
            )

    async def position(self, mmsi: int, ts: datetime, lat: float, lon: float) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                text(
                    """INSERT INTO positions (mmsi, ts, geom, sog_kn, source, event_id)
                    VALUES (:m, :ts, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography,
                            9.0, 'simulator', :eid)"""
                ),
                {"m": mmsi, "ts": ts, "lat": lat, "lon": lon, "eid": f"{mmsi}-{ts.isoformat()}"},
            )


SANTOS_BBOX = "-46.45,-24.10,-46.20,-23.85"
