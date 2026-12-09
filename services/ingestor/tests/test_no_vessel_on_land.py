"""No simulated vessel may sail over land.

`data/santos-land.geojson` is the land of the Santos area (lon -46.55..-46.10, lat -24.20..-23.80),
built from the OpenStreetMap coastline and water bodies (c) OpenStreetMap contributors, ODbL.
The routes in `santos.py` follow the real estuary; this test keeps them honest.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from shapely.geometry import LineString, Point, shape

from harbor_ingestor import santos
from harbor_ingestor.simulator import Simulator

LAND = shape(json.loads((Path(__file__).parent / "data" / "santos-land.geojson").read_text()))
START = datetime(2026, 12, 9, tzinfo=UTC)


def on_land(lat: float, lon: float) -> bool:
    return bool(LAND.contains(Point(lon, lat)))


def crosses_land(points: tuple[tuple[float, float], ...]) -> bool:
    return bool(LineString([(lon, lat) for lat, lon in points]).intersects(LAND))


def test_the_named_places_are_in_water() -> None:
    places = [santos.SEA_ENTRY, santos.OUTER_MARK, santos.ENTRANCE, santos.BAY_TURN, santos.MOUTH]
    places += [*santos.CHANNEL, *santos.BERTHS, *santos.ANCHORAGES]
    assert [p for p in places if on_land(*p)] == []


def test_every_route_stays_in_water() -> None:
    routes = [santos.route_sea_to_berth(i) for i in range(len(santos.CHANNEL))]
    routes += [
        santos.route_anchorage_to_berth(anchorage, i)
        for anchorage in santos.ANCHORAGES
        for i in range(len(santos.CHANNEL))
    ]
    routes.append(santos.route_coastal(santos.COASTAL_LAT))
    assert [r.points for r in routes if crosses_land(r.points)] == []


@pytest.mark.parametrize("seed", [1, 42])
def test_no_regular_or_scenario_vessel_route_crosses_land(seed: int) -> None:
    sim = Simulator(seed=seed, vessels=300, start=START)
    bad = [v.name for v in sim._vessels if crosses_land(v.route.points)]  # noqa: SLF001
    assert bad == []


def test_no_emitted_position_is_on_land() -> None:
    """Includes the lateral offset of each lane and the GPS noise, over 3 simulated hours."""
    sim = Simulator(seed=42, vessels=300, start=START)
    positions = 0
    on_land_count = 0
    for half_hour in range(1, 7):
        for message in sim.advance_to(START + timedelta(minutes=30 * half_hour)):
            if message.lat is None or message.lon is None:
                continue
            positions += 1
            on_land_count += on_land(message.lat, message.lon)
    assert positions > 10_000
    assert on_land_count == 0
