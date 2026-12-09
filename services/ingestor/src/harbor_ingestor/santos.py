"""Approximate geography of the Port of Santos for the simulator.

Coordinates are rounded approximations of the real access channel (bar, channel, terminals
along the estuary). They are good enough to make traffic look plausible on a map and are
NOT for navigation.
"""

from __future__ import annotations

from harbor_ingestor.geo import Route, destination

Point = tuple[float, float]  # (lat, lon)

SEA_ENTRY: Point = (-24.095, -46.215)
OUTER_MARK: Point = (-24.040, -46.262)
ENTRANCE: Point = (-24.008, -46.298)  # the "barra"
CHANNEL: tuple[Point, ...] = (
    (-23.992, -46.302),
    (-23.975, -46.308),
    (-23.955, -46.317),
    (-23.935, -46.326),
    (-23.918, -46.335),
)
ANCHORAGES: tuple[Point, ...] = (
    (-24.050, -46.280),
    (-24.062, -46.300),
    (-24.045, -46.320),
    (-24.070, -46.262),
    (-24.035, -46.290),
)

COASTAL_LAT = -24.065
COASTAL_WEST_LON = -46.440
COASTAL_EAST_LON = -46.215

# Design speeds (knots) per leg.
SPEED_APPROACH = 10.0
SPEED_CHANNEL = 8.0
SPEED_LAST_LEG = 4.0
SPEED_SEA = 13.0


def berth(channel_index: int) -> Point:
    """A berth alongside the channel: 120 m off the channel axis."""
    lat, lon = CHANNEL[channel_index]
    return destination(lat, lon, 60.0, 120.0)


def _channel_to(channel_index: int) -> tuple[list[Point], list[float]]:
    points = [ENTRANCE, *CHANNEL[: channel_index + 1], berth(channel_index)]
    speeds = [SPEED_CHANNEL] * (len(points) - 2) + [SPEED_LAST_LEG]
    return points, speeds


def route_anchorage_to_berth(anchorage: Point, channel_index: int) -> Route:
    points, speeds = _channel_to(channel_index)
    return Route.build([anchorage, *points], [SPEED_APPROACH, *speeds])


def route_sea_to_berth(channel_index: int) -> Route:
    points, speeds = _channel_to(channel_index)
    return Route.build([SEA_ENTRY, OUTER_MARK, *points], [SPEED_SEA, SPEED_APPROACH, *speeds])


def route_coastal(lat: float) -> Route:
    return Route.build([(lat, COASTAL_WEST_LON), (lat, COASTAL_EAST_LON)], [SPEED_SEA])
