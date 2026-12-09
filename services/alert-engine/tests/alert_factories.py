from __future__ import annotations

from datetime import UTC, datetime, timedelta

from shapely.geometry import box
from shapely.prepared import prep

from harbor_alerts.geo import METERS_PER_NM
from harbor_alerts.model import Position, Zone

T0 = datetime(2026, 12, 9, 12, 0, 0, tzinfo=UTC)
M_PER_DEG_LAT = 111_194.9


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def pos(
    mmsi: int,
    seconds: float,
    lat: float,
    lon: float,
    sog: float | None = 10.0,
    cog: float | None = 0.0,
) -> Position:
    return Position(mmsi=mmsi, t=at(seconds), lat=lat, lon=lon, sog_kn=sog, cog_deg=cog)


def zone(
    zone_id: str = "z1",
    kind: str = "restricted",
    limit: float | None = None,
    bounds: tuple[float, float, float, float] = (-46.31, -24.01, -46.29, -23.99),
) -> Zone:
    """A rectangle (west, south, east, north) around -46.30, -24.00."""
    return Zone(
        id=zone_id,
        name=f"zone {zone_id}",
        kind=kind,
        speed_limit_kn=limit,
        geometry=prep(box(*bounds)),
    )


def nm_north(lat: float, nm: float) -> float:
    return lat + nm * METERS_PER_NM / M_PER_DEG_LAT
