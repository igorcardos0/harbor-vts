from datetime import UTC, datetime, timedelta

import httpx
import pytest
from api_support import SANTOS_BBOX, Data

from harbor_api import limits

pytestmark = pytest.mark.integration


async def seed_fleet(data: Data) -> None:
    await data.vessel(
        710000001, name="MSC SANTOS", imo=9100001, ship_type_group="cargo", length_m=300
    )
    await data.vessel(710000002, name="OLD TANKER", imo=9100002, ship_type_group="tanker")
    await data.vessel(710000003, name="FAR AWAY", imo=9100003)
    await data.vessel(710000004)  # no static data yet, no position
    await data.last(710000001, -23.98, -46.30)
    await data.last(710000002, -24.00, -46.28, ago_s=3600)  # silent for one hour
    await data.last(710000003, 60.15, 24.95)  # Helsinki


async def test_vessels_in_area_returns_only_recent_vessels_inside_the_box(
    client: httpx.AsyncClient, viewer: dict[str, str], data: Data
) -> None:
    await seed_fleet(data)
    response = await client.get(f"/vessels?bbox={SANTOS_BBOX}", headers=viewer)
    assert response.status_code == 200
    (ship,) = response.json()  # the stale one and the one in Finland are filtered out
    assert ship["mmsi"] == 710000001
    assert (ship["name"], ship["grp"], ship["len"]) == ("MSC SANTOS", "cargo", 300)
    assert (ship["lat"], ship["lon"]) == (pytest.approx(-23.98), pytest.approx(-46.30))
    assert (ship["sog"], ship["cog"], ship["hdg"], ship["st"]) == (10.0, 88.0, 90, 0)


async def test_since_min_widens_the_window(
    client: httpx.AsyncClient, viewer: dict[str, str], data: Data
) -> None:
    await seed_fleet(data)
    response = await client.get(f"/vessels?bbox={SANTOS_BBOX}&since_min=120", headers=viewer)
    assert {v["mmsi"] for v in response.json()} == {710000001, 710000002}


@pytest.mark.parametrize(
    "bbox",
    [
        "",
        "1,2,3",
        "a,b,c,d",
        "-46.2,-24.1,-46.4,-23.8",
        "-46.4,-23.8,-46.2,-24.1",
        "-200,-24,-46,-23",
        "-46,-95,-45,-23",
    ],
)
async def test_invalid_bbox_is_a_422_problem(
    client: httpx.AsyncClient, viewer: dict[str, str], bbox: str
) -> None:
    response = await client.get(f"/vessels?bbox={bbox}", headers=viewer)
    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"


async def test_the_result_is_capped(
    client: httpx.AsyncClient, viewer: dict[str, str], data: Data, monkeypatch: pytest.MonkeyPatch
) -> None:
    await seed_fleet(data)
    await data.last(710000004, -23.97, -46.31)
    monkeypatch.setattr("harbor_api.routes.vessels.MAX_VESSELS", 1)
    response = await client.get(f"/vessels?bbox={SANTOS_BBOX}", headers=viewer)
    assert len(response.json()) == 1


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("santos", {710000001}),  # name, case-insensitive, contains
        ("TANK", {710000002}),
        ("710000003", {710000003}),  # MMSI
        ("9100001", {710000001}),  # IMO
        ("7100000", {710000001, 710000002, 710000003, 710000004}),  # MMSI prefix
        ("%%", set()),  # wildcard characters are not interpreted
        ("zzz", set()),
    ],
)
async def test_search(
    client: httpx.AsyncClient, viewer: dict[str, str], data: Data, query: str, expected: set[int]
) -> None:
    await seed_fleet(data)
    response = await client.get("/vessels/search", params={"q": query}, headers=viewer)
    assert {h["mmsi"] for h in response.json()} == expected


async def test_search_needs_at_least_two_characters(
    client: httpx.AsyncClient, viewer: dict[str, str]
) -> None:
    assert (await client.get("/vessels/search?q=a", headers=viewer)).status_code == 422


async def test_vessel_detail_joins_static_data_and_last_position(
    client: httpx.AsyncClient, viewer: dict[str, str], data: Data
) -> None:
    await seed_fleet(data)
    body = (await client.get("/vessels/710000001", headers=viewer)).json()
    assert body["name"] == "MSC SANTOS" and body["imo"] == 9100001
    assert body["position"]["lat"] == pytest.approx(-23.98)

    bare = (await client.get("/vessels/710000004", headers=viewer)).json()
    assert bare["name"] is None and bare["position"] is None


async def test_unknown_vessel_is_a_404_problem(
    client: httpx.AsyncClient, viewer: dict[str, str]
) -> None:
    response = await client.get("/vessels/123456789", headers=viewer)
    assert response.status_code == 404
    assert response.json()["detail"] == "No vessel with MMSI 123456789."


async def test_track_is_ordered_and_limited_to_the_interval(
    client: httpx.AsyncClient, viewer: dict[str, str], data: Data
) -> None:
    await data.vessel(710000001)
    now = datetime.now(UTC).replace(microsecond=0)
    for minutes in (50, 40, 30, 20, 10):  # inserted out of order on purpose
        await data.position(
            710000001, now - timedelta(minutes=minutes), -24.0 + minutes / 1000, -46.3
        )
    await data.position(
        710000001, now - timedelta(hours=5), -24.5, -46.3
    )  # outside the default hour

    points = (await client.get("/vessels/710000001/track", headers=viewer)).json()["points"]
    assert len(points) == 5
    times = [p["t"] for p in points]
    assert times == sorted(times)
    assert points[0]["lat"] == pytest.approx(-23.95)

    wider = await client.get(
        "/vessels/710000001/track",
        params={"from": (now - timedelta(hours=6)).isoformat(), "to": now.isoformat()},
        headers=viewer,
    )
    assert len(wider.json()["points"]) == 6


@pytest.mark.parametrize(
    "params",
    [
        {"from": "2026-12-09T10:00:00Z", "to": "2026-12-10T12:00:00Z"},  # > 24 h
        {"from": "2026-12-09T10:00:00Z", "to": "2026-12-09T09:00:00Z"},  # backwards
        {"from": "2026-12-09T10:00:00", "to": "2026-12-09T11:00:00"},  # no timezone
        {"from": "yesterday"},
    ],
)
async def test_track_rejects_bad_intervals(
    client: httpx.AsyncClient, viewer: dict[str, str], params: dict[str, str]
) -> None:
    response = await client.get("/vessels/1/track", params=params, headers=viewer)
    assert response.status_code == 422


async def test_playback_returns_one_sample_per_vessel_per_step(
    client: httpx.AsyncClient, viewer: dict[str, str], data: Data
) -> None:
    await data.vessel(710000001)
    await data.vessel(710000002)
    base = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=30)
    base -= timedelta(seconds=base.timestamp() % 60)  # align to a minute so buckets are stable
    for second in range(0, 60, 2):  # a report every 2 s for one minute
        await data.position(
            710000001, base + timedelta(seconds=second), -23.98, -46.30 + second / 1e4
        )
    await data.position(710000002, base + timedelta(seconds=1), -23.97, -46.31)
    await data.position(
        710000002, base + timedelta(seconds=1, milliseconds=500), 60.0, 24.0
    )  # outside the box

    params = {
        "bbox": SANTOS_BBOX,
        "from": base.isoformat(),
        "to": (base + timedelta(minutes=1)).isoformat(),
        "step_s": "10",
    }
    body = (await client.get("/playback", params=params, headers=viewer)).json()
    assert body["step_s"] == 10
    assert [f["t"] for f in body["frames"]] == sorted(f["t"] for f in body["frames"])
    assert len(body["frames"]) == 6  # 60 s / 10 s
    for frame in body["frames"]:
        per_vessel = [i["mmsi"] for i in frame["items"]]
        assert len(per_vessel) == len(set(per_vessel))  # at most one item per vessel
    assert {i["mmsi"] for f in body["frames"] for i in f["items"]} == {710000001, 710000002}


async def test_playback_limits(
    client: httpx.AsyncClient, viewer: dict[str, str], data: Data, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    too_long = {
        "bbox": SANTOS_BBOX,
        "from": (now - timedelta(hours=3)).isoformat(),
        "to": now.isoformat(),
    }
    assert (await client.get("/playback", params=too_long, headers=viewer)).status_code == 422

    await data.vessel(710000001)
    for second in (0, 30):
        await data.position(710000001, now - timedelta(minutes=5, seconds=second), -23.98, -46.3)
    monkeypatch.setattr("harbor_api.routes.vessels.MAX_PLAYBACK_ROWS", 1)
    big = {
        "bbox": SANTOS_BBOX,
        "from": (now - timedelta(minutes=10)).isoformat(),
        "to": now.isoformat(),
        "step_s": "1",
    }
    response = await client.get("/playback", params=big, headers=viewer)
    assert response.status_code == 422 and "Too much data" in response.json()["detail"]


def test_limits_constants_match_the_spec() -> None:
    assert limits.MAX_TRACK == timedelta(hours=24)
    assert limits.MAX_PLAYBACK == timedelta(hours=2)
