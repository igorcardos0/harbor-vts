import json
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from harbor_api.seed import ZONES_FILE, seed_zones

pytestmark = pytest.mark.integration

SQUARE = {
    "type": "Polygon",
    "coordinates": [
        [[-46.30, -24.00], [-46.28, -24.00], [-46.28, -23.98], [-46.30, -23.98], [-46.30, -24.00]]
    ],
}
BOWTIE = {  # a self-crossing polygon: syntactically fine, geometrically invalid
    "type": "Polygon",
    "coordinates": [[[0, 0], [2, 2], [2, 0], [0, 2], [0, 0]]],
}


def feature(geometry: dict[str, Any] = SQUARE, **props: Any) -> dict[str, Any]:
    properties = {"name": "Test zone", "kind": "restricted", **props}
    return {"type": "Feature", "properties": properties, "geometry": geometry}


# -- zones ---------------------------------------------------------------------------------


async def test_the_seed_loads_the_zones_of_santos_and_is_idempotent(engine: AsyncEngine) -> None:
    assert await seed_zones(engine) == 4
    assert await seed_zones(engine) == 0
    expected = json.loads(ZONES_FILE.read_text())["features"]
    assert len(expected) == 4


async def test_zones_are_listed_as_a_feature_collection(
    client: httpx.AsyncClient, viewer: dict[str, str], engine: AsyncEngine
) -> None:
    await seed_zones(engine)
    body = (await client.get("/zones", headers=viewer)).json()
    assert body["type"] == "FeatureCollection"
    by_name = {f["properties"]["name"]: f for f in body["features"]}
    assert by_name["Canal de acesso"]["properties"]["speed_limit_kn"] == 10
    assert by_name["Canal de acesso"]["geometry"]["type"] == "Polygon"
    assert by_name["Fundeadouro"]["properties"]["kind"] == "anchorage"


async def test_admin_creates_updates_and_deletes_a_zone(
    client: httpx.AsyncClient, admin: dict[str, str], viewer: dict[str, str]
) -> None:
    created = await client.post("/zones", json=feature(speed_limit_kn=8), headers=admin)
    assert created.status_code == 201
    zone = created.json()
    assert zone["properties"] == {
        "name": "Test zone", "kind": "restricted", "speed_limit_kn": 8, "active": True,
    }  # fmt: skip

    updated = await client.put(
        f"/zones/{zone['id']}",
        json=feature(name="Renamed", kind="berth", active=False),
        headers=admin,
    )
    assert updated.status_code == 200 and updated.json()["properties"]["name"] == "Renamed"
    # Deactivated zones disappear from the map but are kept.
    assert (await client.get("/zones", headers=viewer)).json()["features"] == []

    assert (await client.delete(f"/zones/{zone['id']}", headers=admin)).status_code == 204
    assert (await client.delete(f"/zones/{zone['id']}", headers=admin)).status_code == 404
    assert (
        await client.put(f"/zones/{zone['id']}", json=feature(), headers=admin)
    ).status_code == 404


@pytest.mark.parametrize(
    ("geometry", "needle"),
    [
        (BOWTIE, "not valid"),
        ({"type": "Point", "coordinates": [0, 0]}, "Polygon"),
        ({"type": "Polygon", "coordinates": []}, "Polygon"),
        ({"type": "Polygon", "coordinates": [[[0, 0], [1, 1]]]}, "polygon"),
        ({}, "Polygon"),
    ],
)
async def test_invalid_geometry_is_a_422(
    client: httpx.AsyncClient, admin: dict[str, str], geometry: dict[str, Any], needle: str
) -> None:
    response = await client.post("/zones", json=feature(geometry), headers=admin)
    assert response.status_code == 422
    assert needle in response.json()["detail"]


@pytest.mark.parametrize("props", [{"kind": "swimming_pool"}, {"name": ""}, {"speed_limit_kn": -5}])
async def test_invalid_zone_properties_are_a_422(
    client: httpx.AsyncClient, admin: dict[str, str], props: dict[str, Any]
) -> None:
    assert (await client.post("/zones", json=feature(**props), headers=admin)).status_code == 422


async def test_a_zone_with_alerts_cannot_be_deleted(
    client: httpx.AsyncClient, admin: dict[str, str], engine: AsyncEngine
) -> None:
    zone_id = (await client.post("/zones", json=feature(), headers=admin)).json()["id"]
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """INSERT INTO alerts (dedup_key, type, severity, state, zone_id)
                VALUES ('k', 'zone_entry', 'info', 'open', CAST(:z AS uuid))"""
            ),
            {"z": zone_id},
        )
    response = await client.delete(f"/zones/{zone_id}", headers=admin)
    assert response.status_code == 409 and "Deactivate" in response.json()["detail"]


# -- alerts --------------------------------------------------------------------------------


async def add_alerts(engine: AsyncEngine, count: int, state: str = "open") -> list[str]:
    ids = []
    async with engine.begin() as conn:
        for i in range(count):
            row = await conn.execute(
                text(
                    """INSERT INTO alerts (dedup_key, type, severity, state, mmsi, data, opened_at)
                    VALUES (:k, 'speed_limit', 'medium', :s, 710000001, '{"sog": 18}',
                            now() - make_interval(secs => :age)) RETURNING id::text"""
                ),
                {"k": f"{state}-{i}", "s": state, "age": (count - i) * 10},
            )
            ids.append(row.scalar_one())
    return ids


async def test_alerts_are_listed_newest_first_with_filters(
    client: httpx.AsyncClient, viewer: dict[str, str], engine: AsyncEngine
) -> None:
    await add_alerts(engine, 3, "open")
    await add_alerts(engine, 2, "closed")
    everything = (await client.get("/alerts", headers=viewer)).json()["items"]
    assert len(everything) == 5
    opened = [a["opened_at"] for a in everything]
    assert opened == sorted(opened, reverse=True)

    only_open = (await client.get("/alerts?state=open", headers=viewer)).json()["items"]
    assert {a["state"] for a in only_open} == {"open"} and len(only_open) == 3
    assert (await client.get("/alerts?type=collision_risk", headers=viewer)).json()["items"] == []
    assert (await client.get("/alerts?state=bogus", headers=viewer)).status_code == 422


async def test_alerts_are_paginated_by_cursor_without_gaps_or_repeats(
    client: httpx.AsyncClient, viewer: dict[str, str], engine: AsyncEngine
) -> None:
    created = await add_alerts(engine, 5)
    seen: list[str] = []
    cursor = None
    for _ in range(10):
        params = {"limit": "2", **({"cursor": cursor} if cursor else {})}
        page = (await client.get("/alerts", params=params, headers=viewer)).json()
        seen += [a["id"] for a in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert sorted(seen) == sorted(created) and len(seen) == len(set(seen)) == 5
    assert (await client.get("/alerts?cursor=garbage", headers=viewer)).status_code == 422


async def test_an_operator_acknowledges_an_alert_and_it_is_idempotent(
    client: httpx.AsyncClient, operator: dict[str, str], viewer: dict[str, str], engine: AsyncEngine
) -> None:
    (alert_id,) = await add_alerts(engine, 1)
    assert (await client.post(f"/alerts/{alert_id}/ack", headers=viewer)).status_code == 403

    first = await client.post(f"/alerts/{alert_id}/ack", headers=operator)
    assert first.status_code == 200 and first.json()["state"] == "acknowledged"
    stamp = first.json()["acknowledged_at"]
    second = await client.post(f"/alerts/{alert_id}/ack", headers=operator)
    assert second.status_code == 200 and second.json()["acknowledged_at"] == stamp


async def test_acknowledging_a_closed_alert_does_not_reopen_it(
    client: httpx.AsyncClient, operator: dict[str, str], engine: AsyncEngine
) -> None:
    (alert_id,) = await add_alerts(engine, 1, "closed")
    response = await client.post(f"/alerts/{alert_id}/ack", headers=operator)
    assert response.json()["state"] == "closed"


async def test_acknowledging_an_unknown_alert_is_a_404(
    client: httpx.AsyncClient, operator: dict[str, str]
) -> None:
    unknown = "00000000-0000-0000-0000-000000000000"
    assert (await client.post(f"/alerts/{unknown}/ack", headers=operator)).status_code == 404


@pytest.mark.parametrize("bad_id", ["not-a-uuid", "123"])
async def test_a_malformed_id_is_a_422_not_a_500(
    client: httpx.AsyncClient, operator: dict[str, str], admin: dict[str, str], bad_id: str
) -> None:
    assert (await client.post(f"/alerts/{bad_id}/ack", headers=operator)).status_code == 422
    assert (await client.delete(f"/zones/{bad_id}", headers=admin)).status_code == 422
