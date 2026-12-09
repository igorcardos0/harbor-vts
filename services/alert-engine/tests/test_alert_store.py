import json
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest

from harbor_alerts.model import Alert, Change
from harbor_alerts.store import Store

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
SQUARE = {
    "type": "Polygon",
    "coordinates": [
        [[-46.31, -24.01], [-46.29, -24.01], [-46.29, -23.99], [-46.31, -23.99], [-46.31, -24.01]]
    ],
}


def alert(
    key: str = "cpa:1:2", alert_id: str = "11111111-1111-4111-8111-111111111111", **kw
) -> Alert:  # type: ignore[no-untyped-def]
    base = dict(
        id=alert_id, dedup_key=key, type="collision_risk", severity="medium", mmsi=1, other_mmsi=2,
        zone_id=None, data={"cpa_nm": 0.1}, opened_at=NOW, updated_at=NOW,
    )  # fmt: skip
    return Alert(**{**base, **kw})  # type: ignore[arg-type]


async def rows(dsn: str) -> list[asyncpg.Record]:
    conn = await asyncpg.connect(dsn)
    try:
        return await conn.fetch("SELECT * FROM alerts ORDER BY opened_at")
    finally:
        await conn.close()


async def test_active_zones_are_loaded_as_polygons(store: Store, clean_db: str) -> None:
    conn = await asyncpg.connect(clean_db)
    try:
        for name, active in (("on", True), ("off", False)):
            await conn.execute(
                "INSERT INTO zones (name, kind, geom, speed_limit_kn, active) "
                "VALUES ($1, 'restricted', ST_SetSRID(ST_GeomFromGeoJSON($2), 4326), 8, $3)",
                name, json.dumps(SQUARE), active,
            )  # fmt: skip
    finally:
        await conn.close()
    zones = await store.load_zones()
    assert [z.name for z in zones] == ["on"] and zones[0].speed_limit_kn == 8
    from shapely.geometry import Point

    assert zones[0].geometry.contains(Point(-46.30, -24.00))
    assert not zones[0].geometry.contains(Point(-46.0, -24.0))


async def test_saving_the_same_change_twice_keeps_one_row(store: Store, clean_db: str) -> None:
    change = Change("opened", alert())
    await store.save([change])
    await store.save([change])
    (row,) = await rows(clean_db)
    assert row["dedup_key"] == "cpa:1:2" and row["state"] == "open"


async def test_an_update_changes_severity_and_data(store: Store, clean_db: str) -> None:
    await store.save([Change("opened", alert())])
    later = NOW + timedelta(minutes=3)
    await store.save(
        [Change("updated", alert(severity="high", data={"cpa_nm": 0.05}, updated_at=later))]
    )
    (row,) = await rows(clean_db)
    assert row["severity"] == "high" and json.loads(row["data"]) == {"cpa_nm": 0.05}
    assert row["updated_at"] == later


async def test_an_acknowledgement_survives_the_engine_refreshing_the_alert(
    store: Store, clean_db: str
) -> None:
    await store.save([Change("opened", alert())])
    conn = await asyncpg.connect(clean_db)
    await conn.execute("UPDATE alerts SET state = 'acknowledged', acknowledged_at = now()")
    await conn.close()
    await store.save([Change("updated", alert(updated_at=NOW + timedelta(seconds=15)))])
    (row,) = await rows(clean_db)
    assert row["state"] == "acknowledged"


async def test_closing_overrides_an_acknowledgement(store: Store, clean_db: str) -> None:
    await store.save([Change("opened", alert())])
    conn = await asyncpg.connect(clean_db)
    await conn.execute("UPDATE alerts SET state = 'acknowledged'")
    await conn.close()
    closed = alert(
        state="closed", closed_at=NOW + timedelta(minutes=5), updated_at=NOW + timedelta(minutes=5)
    )
    await store.save([Change("closed", closed)])
    (row,) = await rows(clean_db)
    assert row["state"] == "closed" and row["closed_at"] is not None


async def test_a_different_id_for_an_open_dedup_key_updates_the_existing_row(
    store: Store, clean_db: str
) -> None:
    """The engine lost its state and re-detected: the unique index must not make it crash."""
    await store.save([Change("opened", alert())])
    other_id = "22222222-2222-4222-8222-222222222222"
    await store.save([Change("opened", alert(alert_id=other_id, severity="high"))])
    (row,) = await rows(clean_db)
    assert str(row["id"]).startswith("1111") and row["severity"] == "high"


async def test_open_alerts_are_loaded_for_a_restart(store: Store) -> None:
    await store.save(
        [
            Change("opened", alert("cpa:1:2")),
            Change(
                "opened",
                alert(
                    "ais_lost:9",
                    "33333333-3333-4333-8333-333333333333",
                    mmsi=9,
                    other_mmsi=None,
                    type="ais_lost",
                ),
            ),
            Change(
                "closed",
                alert(
                    "cpa:5:6", "44444444-4444-4444-8444-444444444444", state="closed", closed_at=NOW
                ),
            ),
        ]
    )
    loaded = await store.load_open_alerts()
    assert sorted(a.dedup_key for a in loaded) == ["ais_lost:9", "cpa:1:2"]
    assert loaded[0].data  # jsonb decoded to a dict
