"""Approximate geography of the Port of Santos for the simulator.

Coordinates are rounded approximations of the real access channel (bar, channel, terminals
along the estuary). They are good enough to make traffic look plausible on a map and are
NOT for navigation.
"""

from __future__ import annotations

from harbor_ingestor.geo import Route

Point = tuple[float, float]  # (lat, lon)

SEA_ENTRY: Point = (-24.100, -46.300)
OUTER_MARK: Point = (-24.051, -46.3292)
ENTRANCE: Point = (-24.003, -46.3292)  # the "barra": open water in the bay, off the Santos beach
BAY_TURN: Point = (-23.9924, -46.3186)
MOUTH: Point = (
    -23.9924,
    -46.3076,
)  # off the Santos beach, where the channel turns into the estuary
# The access channel follows the mid-line of the real estuary (OpenStreetMap coastline), at least
# 130 m from either bank: it enters between Santos and Guaruja, bends north-east, then north-west.
CHANNEL: tuple[Point, ...] = (
    (-23.9936, -46.3016),
    (-23.9900, -46.2948),
    (-23.9852, -46.2894),
    (-23.9782, -46.2884),
    (-23.9738, -46.2902),
    (-23.9684, -46.2940),
    (-23.9600, -46.3014),
    (-23.9536, -46.3064),
    (-23.9486, -46.3092),
    (-23.9414, -46.3106),
    (-23.9378, -46.3114),
)
# One berth per channel point, about 45 m off the bank (all verified to be in water).
BERTHS: tuple[Point, ...] = (
    (-23.9952, -46.3013),
    (-23.9885, -46.2957),
    (-23.9863, -46.2880),
    (-23.9775, -46.2863),
    (-23.9742, -46.2929),
    (-23.9701, -46.2962),
    (-23.9614, -46.3032),
    (-23.9548, -46.3079),
    (-23.9493, -46.3114),
    (-23.9417, -46.3127),
    (-23.9384, -46.3132),
)
ANCHORAGES: tuple[Point, ...] = (
    (-24.052, -46.312),
    (-24.062, -46.335),
    (-24.075, -46.300),
    (-24.058, -46.350),
    (-24.070, -46.320),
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
    """The berth next to channel point `channel_index`."""
    return BERTHS[channel_index]


def _channel_to(channel_index: int) -> tuple[list[Point], list[float]]:
    points = [ENTRANCE, BAY_TURN, MOUTH, *CHANNEL[: channel_index + 1], berth(channel_index)]
    speeds = [SPEED_CHANNEL] * (len(points) - 2) + [SPEED_LAST_LEG]
    return points, speeds


def route_anchorage_to_berth(anchorage: Point, channel_index: int) -> Route:
    points, speeds = _channel_to(channel_index)
    # Via the outer mark: a straight line from the eastern anchorages cuts the Guaruja headland.
    speeds = [SPEED_APPROACH, SPEED_APPROACH, *speeds]
    return Route.build([anchorage, OUTER_MARK, *points], speeds)


def route_sea_to_berth(channel_index: int) -> Route:
    points, speeds = _channel_to(channel_index)
    return Route.build([SEA_ENTRY, OUTER_MARK, *points], [SPEED_SEA, SPEED_APPROACH, *speeds])


def route_coastal(lat: float) -> Route:
    return Route.build([(lat, COASTAL_WEST_LON), (lat, COASTAL_EAST_LON)], [SPEED_SEA])
