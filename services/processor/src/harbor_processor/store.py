"""PostgreSQL writes. Every statement is idempotent: running the same batch twice changes nothing.

That property is what lets the consumer be "at least once" (commit the offset only after the
write) and still end up with exactly one row per message.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any

import asyncpg

from harbor_processor.normalize import PositionRecord, StaticRecord
from harbor_processor.partitions import drop_expired, ensure_partitions

# `ST_MakePoint` takes (x, y) = (lon, lat). Swapping them is the classic PostGIS bug.
_POINT = "ST_SetSRID(ST_MakePoint($4, $3), 4326)::geography"

# A static message for an unknown vessel creates the vessel; a position needs the row to exist
# because vessel_last_position references it.
SQL_ENSURE_VESSEL = "INSERT INTO vessels (mmsi) VALUES ($1) ON CONFLICT DO NOTHING"

# Same (mmsi, ts) twice -> second one ignored. This is the idempotency of the history.
SQL_INSERT_POSITION = f"""
INSERT INTO positions (mmsi, ts, geom, sog_kn, cog_deg, heading_deg, nav_status, source, event_id)
VALUES ($1, $2, {_POINT}, $5, $6, $7, $8, $9, $10)
ON CONFLICT (mmsi, ts) DO NOTHING
"""

# Only a NEWER position replaces the stored one: an old message arriving late (Kafka
# redelivery, replay, DLQ reprocessing) must never move a vessel back in time.
SQL_UPSERT_LAST_POSITION = f"""
INSERT INTO vessel_last_position (mmsi, ts, geom, sog_kn, cog_deg, heading_deg, nav_status, source)
VALUES ($1, $2, {_POINT}, $5, $6, $7, $8, $9)
ON CONFLICT (mmsi) DO UPDATE SET
    ts = EXCLUDED.ts, geom = EXCLUDED.geom, sog_kn = EXCLUDED.sog_kn,
    cog_deg = EXCLUDED.cog_deg, heading_deg = EXCLUDED.heading_deg,
    nav_status = EXCLUDED.nav_status, source = EXCLUDED.source
WHERE vessel_last_position.ts < EXCLUDED.ts
"""

# COALESCE: a message that does not know a field (null) must not erase what we already know.
SQL_UPSERT_STATIC = """
INSERT INTO vessels (mmsi, imo, name, callsign, ship_type, ship_type_group,
                     length_m, beam_m, draught_m, destination, eta, updated_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, now())
ON CONFLICT (mmsi) DO UPDATE SET
    imo = COALESCE(EXCLUDED.imo, vessels.imo),
    name = COALESCE(EXCLUDED.name, vessels.name),
    callsign = COALESCE(EXCLUDED.callsign, vessels.callsign),
    ship_type = COALESCE(EXCLUDED.ship_type, vessels.ship_type),
    ship_type_group = COALESCE(EXCLUDED.ship_type_group, vessels.ship_type_group),
    length_m = COALESCE(EXCLUDED.length_m, vessels.length_m),
    beam_m = COALESCE(EXCLUDED.beam_m, vessels.beam_m),
    draught_m = COALESCE(EXCLUDED.draught_m, vessels.draught_m),
    destination = COALESCE(EXCLUDED.destination, vessels.destination),
    eta = COALESCE(EXCLUDED.eta, vessels.eta),
    updated_at = now()
"""


def _position_args(r: PositionRecord) -> tuple[Any, ...]:
    return (
        r.mmsi, r.ts, r.lat, r.lon, r.sog_kn, r.cog_deg, r.heading_deg, r.nav_status, r.source,
    )  # fmt: skip


class Store:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    @classmethod
    async def connect(cls, dsn: str, *, max_size: int = 5) -> Store:
        # command_timeout: a database that accepts the connection and then hangs must fail the
        # statement (a transient error to retry) instead of freezing the consumer forever.
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=max_size, command_timeout=15)
        return cls(pool)

    async def close(self) -> None:
        await self._pool.close()

    async def save(
        self, positions: Sequence[PositionRecord], statics: Sequence[StaticRecord]
    ) -> None:
        """Write a batch in ONE transaction: all of it or none of it."""
        if not positions and not statics:
            return
        mmsis = sorted({p.mmsi for p in positions})
        async with self._pool.acquire() as conn, conn.transaction():
            # Order matters: vessels first (foreign key), statics before positions is irrelevant.
            await conn.executemany(SQL_ENSURE_VESSEL, [(m,) for m in mmsis])
            if statics:
                await conn.executemany(
                    SQL_UPSERT_STATIC,
                    [
                        (
                            s.mmsi,
                            s.imo,
                            s.name,
                            s.callsign,
                            s.ship_type,
                            s.ship_type_group,
                            s.length_m,
                            s.beam_m,
                            s.draught_m,
                            s.destination,
                            s.eta,
                        )  # fmt: skip
                        for s in statics
                    ],
                )
            if positions:
                # Oldest first: with the conditional upsert the final row is the newest either
                # way, but this keeps the writes in the order the vessel really moved.
                ordered = sorted(positions, key=lambda p: (p.mmsi, p.ts))
                args = [_position_args(p) for p in ordered]
                await conn.executemany(
                    SQL_INSERT_POSITION,
                    [(*a, p.event_id) for a, p in zip(args, ordered, strict=True)],
                )
                await conn.executemany(SQL_UPSERT_LAST_POSITION, args)

    async def maintain_partitions(self, today: date | None = None, *, keep_days: int = 7) -> None:
        day = today or datetime.now(UTC).date()
        async with self._pool.acquire() as conn:
            await ensure_partitions(conn, day)
            await drop_expired(conn, day, keep_days=keep_days)
