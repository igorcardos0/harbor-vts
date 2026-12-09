"""Input limits. They exist so that no single request can ask the database for the world."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from harbor_api.errors import problem

BBox = tuple[
    float, float, float, float
]  # west, south, east, north (the order Leaflet/MapLibre use)

MAX_TRACK = timedelta(hours=24)
MAX_PLAYBACK = timedelta(hours=2)
MAX_VESSELS = 5000
MAX_TRACK_POINTS = 20_000
MAX_PLAYBACK_ROWS = 150_000


def parse_bbox(value: str) -> BBox:
    try:
        west, south, east, north = (float(part) for part in value.split(","))
    except ValueError:
        raise problem(
            422, detail="bbox must be 'west,south,east,north' in decimal degrees"
        ) from None
    return validate_bbox((west, south, east, north))


def validate_bbox(box: BBox) -> BBox:
    west, south, east, north = box
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise problem(
            422,
            detail="bbox needs west < east and south < north, "
            "within longitude ±180 and latitude ±90",
        )
    return box


def resolve_interval(
    start: datetime | None, end: datetime | None, *, maximum: timedelta, default: timedelta
) -> tuple[datetime, datetime]:
    """`end` defaults to now and `start` to `end - default`; the span may not exceed `maximum`."""
    end = end or datetime.now(UTC)
    start = start or end - default
    if start.tzinfo is None or end.tzinfo is None:
        raise problem(422, detail="timestamps need a timezone (e.g. 2026-12-09T10:00:00Z)")
    if start >= end:
        raise problem(422, detail="'from' must be earlier than 'to'")
    if end - start > maximum:
        raise problem(
            422, detail=f"the interval may not exceed {int(maximum.total_seconds() // 3600)} hours"
        )
    return start, end
