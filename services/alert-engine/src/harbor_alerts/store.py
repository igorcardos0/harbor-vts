"""PostgreSQL access for the alert engine (plain asyncpg, a handful of statements)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any

import asyncpg
from shapely.geometry import shape
from shapely.prepared import prep

from harbor_alerts.model import Alert, Change, Zone
from harbor_common.log import get_logger

log = get_logger(__name__)

_UPSERT = """
INSERT INTO alerts (id, dedup_key, type, severity, state, mmsi, other_mmsi, zone_id, data,
                    opened_at, updated_at, closed_at)
VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $8::uuid, $9::jsonb, $10, $11, $12)
ON CONFLICT (id) DO UPDATE SET
    severity   = EXCLUDED.severity,
    -- an operator's acknowledgement must survive the engine refreshing the alert
    state      = CASE WHEN EXCLUDED.state = 'closed' THEN 'closed'
                      WHEN alerts.state = 'acknowledged' THEN 'acknowledged'
                      ELSE EXCLUDED.state END,
    data       = EXCLUDED.data,
    updated_at = EXCLUDED.updated_at,
    closed_at  = EXCLUDED.closed_at
"""

# The partial unique index allows one open alert per dedup_key. If another id already holds it
# (the engine lost its state and re-detected), update that row instead of failing.
_ADOPT = """
UPDATE alerts SET severity = $2,
    state = CASE WHEN $3 = 'closed' THEN 'closed' ELSE alerts.state END,
    data = $4::jsonb, updated_at = $5, closed_at = $6
WHERE dedup_key = $1 AND state <> 'closed'
"""


class Store:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    @classmethod
    async def connect(cls, dsn: str) -> Store:
        return cls(await asyncpg.create_pool(dsn, min_size=1, max_size=3))

    async def close(self) -> None:
        await self._pool.close()

    async def load_zones(self) -> list[Zone]:
        rows = await self._pool.fetch(
            "SELECT id::text, name, kind, speed_limit_kn, ST_AsGeoJSON(geom) AS geojson "
            "FROM zones WHERE active"
        )
        return [
            Zone(
                id=r["id"],
                name=r["name"],
                kind=r["kind"],
                speed_limit_kn=r["speed_limit_kn"],
                geometry=prep(shape(json.loads(r["geojson"]))),
            )
            for r in rows
        ]

    async def load_open_alerts(self) -> list[Alert]:
        rows = await self._pool.fetch(
            "SELECT id::text, dedup_key, type, severity, mmsi, other_mmsi, zone_id::text, data, "
            "opened_at, updated_at FROM alerts WHERE state <> 'closed' AND mmsi IS NOT NULL"
        )
        return [
            Alert(
                id=r["id"],
                dedup_key=r["dedup_key"],
                type=r["type"],
                severity=r["severity"],
                mmsi=r["mmsi"],
                other_mmsi=r["other_mmsi"],
                zone_id=r["zone_id"],
                data=json.loads(r["data"]) if isinstance(r["data"], str) else dict(r["data"]),
                opened_at=r["opened_at"],
                updated_at=r["updated_at"],
            )
            for r in rows
        ]

    async def save(self, changes: Sequence[Change]) -> None:
        """Write every change in one transaction. Idempotent: the ids are deterministic."""
        if not changes:
            return
        async with self._pool.acquire() as conn, conn.transaction():
            for change in changes:
                await self._save_one(conn, change.alert)

    async def _save_one(self, conn: asyncpg.Connection[Any], a: Alert) -> None:
        args = (
            a.id, a.dedup_key, a.type, a.severity, a.state, a.mmsi, a.other_mmsi, a.zone_id,
            json.dumps(a.data), a.opened_at, a.updated_at, a.closed_at,
        )  # fmt: skip
        try:
            async with conn.transaction():  # a savepoint: a unique violation must not abort all
                await conn.execute(_UPSERT, *args)
        except asyncpg.UniqueViolationError:
            log.warning("alert_adopted", dedup_key=a.dedup_key)
            await conn.execute(
                _ADOPT, a.dedup_key, a.severity, a.state, json.dumps(a.data), a.updated_at,
                a.closed_at,
            )  # fmt: skip


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value)
