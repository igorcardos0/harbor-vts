"""Collision geometry: CPA (closest point of approach) and TCPA (time to it).

Everything runs in a flat local plane in metres. For two vessels less than ~10 NM apart the error
of treating the Earth as flat around them is far below the AIS position error, and it avoids a
projection library. See docs/DOMINIO.md for the derivation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

EARTH_RADIUS_M = 6_371_000.0
METERS_PER_NM = 1852.0
MS_PER_KNOT = METERS_PER_NM / 3600.0
# Below this relative speed (m/s) two vessels are "parallel": TCPA is undefined.
PARALLEL_EPS = 1e-3


@dataclass(frozen=True, slots=True)
class Kinematics:
    lat: float
    lon: float
    sog_kn: float
    cog_deg: float
    age_s: float = 0.0  # seconds between the report and the moment being evaluated


def to_plane(lat: float, lon: float, lat0: float, lon0: float) -> tuple[float, float]:
    """East/north offset in metres from (lat0, lon0)."""
    x = math.radians(lon - lon0) * math.cos(math.radians(lat0)) * EARTH_RADIUS_M
    y = math.radians(lat - lat0) * EARTH_RADIUS_M
    return x, y


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    x, y = to_plane(lat2, lon2, lat1, lon1)
    return math.hypot(x, y)


def velocity(sog_kn: float, cog_deg: float) -> tuple[float, float]:
    """East/north velocity in m/s from speed over ground and course over ground."""
    speed = sog_kn * MS_PER_KNOT
    course = math.radians(cog_deg)
    return speed * math.sin(course), speed * math.cos(course)


def cpa_tcpa(a: Kinematics, b: Kinematics) -> tuple[float, float] | None:
    """(cpa in metres, tcpa in seconds) for two vessels, or None when they are parallel.

    A negative TCPA means the closest point is already behind them: they are moving apart.
    Each vessel is first moved forward by the age of its report, so both are evaluated at the
    same instant even when their last reports are a few seconds apart.
    """
    lat0, lon0 = (a.lat + b.lat) / 2, (a.lon + b.lon) / 2
    va, vb = velocity(a.sog_kn, a.cog_deg), velocity(b.sog_kn, b.cog_deg)
    ax, ay = to_plane(a.lat, a.lon, lat0, lon0)
    bx, by = to_plane(b.lat, b.lon, lat0, lon0)
    ax, ay = ax + va[0] * a.age_s, ay + va[1] * a.age_s
    bx, by = bx + vb[0] * b.age_s, by + vb[1] * b.age_s

    dpx, dpy = bx - ax, by - ay  # relative position
    dvx, dvy = vb[0] - va[0], vb[1] - va[1]  # relative velocity
    dv2 = dvx * dvx + dvy * dvy
    if dv2 < PARALLEL_EPS**2:
        return None
    tcpa = -(dpx * dvx + dpy * dvy) / dv2
    cx, cy = dpx + dvx * tcpa, dpy + dvy * tcpa
    return math.hypot(cx, cy), tcpa
