"""Integration: the real SQL against a real PostGIS (needs Docker)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import asyncpg
import pytest

from harbor_processor.normalize import PositionRecord, StaticRecord
from harbor_processor.partitions import drop_expired, ensure_partitions, partition_name
from harbor_processor.store import Store

pytestmark = pytest.mark.integration

DAY = date(2026, 12, 9)
T0 = datetime(2026, 12, 9, 12, 0, 0, tzinfo=UTC)


def position(
    mmsi: int = 710000001, ts: datetime = T0, lat: float = -23.98, **kw: object
) -> PositionRecord:
    base = PositionRecord(
        mmsi=mmsi, ts=ts, lat=lat, lon=-46.3, sog_kn=10.0, cog_deg=90.0, heading_deg=85,
        nav_status=0, ship_class="A", source="simulator", event_id=f"{mmsi}-{ts.isoformat()}",
    )  # fmt: skip
    return replace(base, **kw)  # type: ignore[arg-type]


def static(mmsi: int = 710000001, **kw: object) -> StaticRecord:
    base = StaticRecord(
        mmsi=mmsi, occurred_at=T0, imo=9100003, name="SIM", callsign="KOSC4", ship_type=80,
        ship_type_group="tanker", length_m=200.0, beam_m=32.0, draught_m=9.0,
        destination="BRSSZ", eta=None, source="simulator", event_id="s",
    )  # fmt: skip
    return replace(base, **kw)  # type: ignore[arg-type]


@pytest.fixture
async def conn(clean_db: str) -> AsyncIterator[asyncpg.Connection]:
    connection = await asyncpg.connect(clean_db)
    await ensure_partitions(connection, DAY)
    yield connection
    await connection.close()


async def count(conn: asyncpg.Connection, table: str) -> int:
    return int(await conn.fetchval(f"SELECT count(*) FROM {table}"))


async def test_the_same_position_twice_is_one_row(store: Store, conn: asyncpg.Connection) -> None:
    await store.save([position()], [])
    await store.save([position()], [])
    await store.save([position(), position()], [])  # duplicate inside one batch as well
    assert await count(conn, "positions") == 1
    assert await count(conn, "vessel_last_position") == 1


async def test_an_old_message_never_moves_the_last_position_back(
    store: Store, conn: asyncpg.Connection
) -> None:
    newer = position(ts=T0 + timedelta(minutes=5), lat=-24.0)
    older = position(ts=T0, lat=-23.9)
    await store.save([newer], [])
    await store.save([older], [])  # arrives late

    last = await conn.fetchrow("SELECT ts, ST_Y(geom::geometry) AS lat FROM vessel_last_position")
    assert last is not None and last["ts"] == newer.ts and last["lat"] == pytest.approx(-24.0)
    assert await count(conn, "positions") == 2  # the history keeps both


async def test_the_last_position_is_the_newest_even_inside_one_batch(
    store: Store, conn: asyncpg.Connection
) -> None:
    batch = [position(ts=T0 + timedelta(seconds=s), lat=-23.0 - s / 1000) for s in (30, 0, 10)]
    await store.save(batch, [])  # deliberately out of order
    ts = await conn.fetchval("SELECT ts FROM vessel_last_position")
    assert ts == T0 + timedelta(seconds=30)


async def test_coordinates_are_stored_as_lat_lon_not_swapped(
    store: Store, conn: asyncpg.Connection
) -> None:
    await store.save([position(lat=-23.98)], [])
    row = await conn.fetchrow(
        "SELECT ST_Y(geom::geometry) AS lat, ST_X(geom::geometry) AS lon FROM positions"
    )
    assert row is not None
    assert (row["lat"], row["lon"]) == (pytest.approx(-23.98), pytest.approx(-46.3))


async def test_static_data_fills_the_vessel_and_null_never_erases_it(
    store: Store, conn: asyncpg.Connection
) -> None:
    await store.save([position()], [static()])
    await store.save([], [static(name=None, destination=None, imo=None, length_m=None)])
    row = await conn.fetchrow(
        "SELECT name, imo, destination, length_m, ship_type_group FROM vessels"
    )
    assert row is not None and dict(row) == {
        "name": "SIM", "imo": 9100003, "destination": "BRSSZ", "length_m": 200.0,
        "ship_type_group": "tanker",
    }  # fmt: skip


async def test_static_data_for_a_vessel_never_seen_creates_it(
    store: Store, conn: asyncpg.Connection
) -> None:
    await store.save([], [static(mmsi=710000009)])
    assert await conn.fetchval("SELECT name FROM vessels WHERE mmsi = 710000009") == "SIM"


async def test_a_failing_batch_writes_nothing(store: Store, conn: asyncpg.Connection) -> None:
    # No partition exists for this day, so the second row is rejected by PostgreSQL.
    far_future = position(mmsi=710000002, ts=T0 + timedelta(days=40))
    with pytest.raises(asyncpg.PostgresError):
        await store.save([position(), far_future], [static()])
    assert await count(conn, "positions") == 0
    assert await count(conn, "vessels") == 0  # the vessel upsert rolled back with it


async def test_partitions_are_created_once_and_cover_the_window(conn: asyncpg.Connection) -> None:
    names = {r["relname"] for r in await conn.fetch(
        "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
        "WHERE i.inhparent = 'positions'::regclass"
    )}  # fmt: skip
    expected = {partition_name(DAY + timedelta(days=d)) for d in range(-1, 4)}
    assert names == expected
    assert await ensure_partitions(conn, DAY) == []  # running again changes nothing
    assert await ensure_partitions(conn, DAY + timedelta(days=1)) == [
        partition_name(DAY + timedelta(days=4))
    ]


async def test_expired_partitions_are_dropped_with_their_rows(
    store: Store, conn: asyncpg.Connection
) -> None:
    old_day = DAY - timedelta(days=9)
    await ensure_partitions(conn, old_day, behind=0, ahead=0)
    await store.save([position(ts=datetime(2026, 11, 30, 10, tzinfo=UTC))], [])
    await store.save([position(mmsi=710000002)], [])
    assert await count(conn, "positions") == 2

    dropped = await drop_expired(conn, DAY, keep_days=7)

    assert dropped == [partition_name(old_day)]
    assert await count(conn, "positions") == 1
    assert await drop_expired(conn, DAY, keep_days=7) == []


async def test_a_track_query_scans_one_partition(store: Store, conn: asyncpg.Connection) -> None:
    await store.save([position()], [])
    plan = "\n".join(
        r[0] for r in await conn.fetch(
            "EXPLAIN SELECT * FROM positions WHERE mmsi = 710000001 "
            "AND ts BETWEEN '2026-12-09 00:00+00' AND '2026-12-09 23:59+00' ORDER BY ts"
        )
    )  # fmt: skip
    assert partition_name(DAY) in plan
    assert partition_name(DAY + timedelta(days=1)) not in plan  # partition pruning works
