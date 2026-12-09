"""Small geodesy helpers and polyline routes (WGS84, spherical earth is enough here)."""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass

EARTH_RADIUS_M = 6_371_008.8
NM_M = 1852.0
KNOT_MS = NM_M / 3600.0  # 1 knot = 1 NM/h = 0.514444 m/s


def destination(
    lat: float, lon: float, bearing_deg: float, distance_m: float
) -> tuple[float, float]:
    """Point reached from (lat, lon) travelling `distance_m` along an initial bearing."""
    angular = distance_m / EARTH_RADIUS_M
    brg = math.radians(bearing_deg)
    lat1, lon1 = math.radians(lat), math.radians(lon)
    lat2 = math.asin(
        math.sin(lat1) * math.cos(angular) + math.cos(lat1) * math.sin(angular) * math.cos(brg)
    )
    lon2 = lon1 + math.atan2(
        math.sin(brg) * math.sin(angular) * math.cos(lat1),
        math.cos(angular) - math.sin(lat1) * math.sin(lat2),
    )
    return math.degrees(lat2), (math.degrees(lon2) + 540.0) % 360.0 - 180.0


def initial_bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial bearing from point 1 to point 2, in degrees [0, 360)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlon = math.radians(lon2 - lon1)
    y = math.sin(dlon) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dlon)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


@dataclass(frozen=True)
class Route:
    """A polyline with a design speed (knots) per segment."""

    points: tuple[tuple[float, float], ...]
    segment_speeds_kn: tuple[float, ...]
    _cumulative_m: tuple[float, ...]
    _bearings: tuple[float, ...]

    @classmethod
    def build(cls, points: list[tuple[float, float]], segment_speeds_kn: list[float]) -> Route:
        if len(points) < 2:
            raise ValueError("a route needs at least two points")
        if len(segment_speeds_kn) != len(points) - 1:
            raise ValueError("one speed per segment is required")
        cumulative = [0.0]
        bearings: list[float] = []
        for (lat1, lon1), (lat2, lon2) in zip(points, points[1:], strict=False):
            cumulative.append(cumulative[-1] + haversine_m(lat1, lon1, lat2, lon2))
            bearings.append(initial_bearing(lat1, lon1, lat2, lon2))
        return cls(tuple(points), tuple(segment_speeds_kn), tuple(cumulative), tuple(bearings))

    @property
    def length_m(self) -> float:
        return self._cumulative_m[-1]

    def segment_at(self, distance_m: float) -> int:
        index = bisect_right(self._cumulative_m, distance_m) - 1
        return min(max(index, 0), len(self.segment_speeds_kn) - 1)

    def locate(self, distance_m: float) -> tuple[float, float, float, int]:
        """(lat, lon, forward bearing, segment index) at `distance_m` from the start."""
        distance_m = min(max(distance_m, 0.0), self.length_m)
        seg = self.segment_at(distance_m)
        lat, lon = self.points[seg]
        lat, lon = destination(lat, lon, self._bearings[seg], distance_m - self._cumulative_m[seg])
        return lat, lon, self._bearings[seg], seg
