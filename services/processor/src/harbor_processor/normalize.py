"""Turns raw AIS events (`ais.raw.v1`) into clean records.

Pure functions, no I/O. AIS encodes "not available" with in-band sentinel values
(lat 91, lon 181, SOG 102.3, COG 360, heading 511, IMO 0, ...). A sentinel that reaches the
database is a silent bug: a vessel "moving at 102.3 knots" or "heading 511 degrees". Here every
sentinel becomes `None`, and a message with no usable position is discarded.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from harbor_common.envelope import Source


class InvalidMessage(ValueError):
    """The message is structurally wrong. Retrying cannot fix it: it goes to the DLQ."""


@dataclass(frozen=True, slots=True)
class PositionRecord:
    mmsi: int
    ts: datetime
    lat: float
    lon: float
    sog_kn: float | None
    cog_deg: float | None
    heading_deg: int | None
    nav_status: int | None
    ship_class: str
    source: Source
    event_id: str


@dataclass(frozen=True, slots=True)
class StaticRecord:
    mmsi: int
    occurred_at: datetime
    imo: int | None
    name: str | None
    callsign: str | None
    ship_type: int | None
    ship_type_group: str | None
    length_m: float | None
    beam_m: float | None
    draught_m: float | None
    destination: str | None
    eta: datetime | None
    source: Source
    event_id: str


def parse_ts(value: object) -> datetime:
    """Parse the envelope timestamp (`2026-12-09T11:32:10.123Z`) into an aware UTC datetime."""
    if not isinstance(value, str):
        raise InvalidMessage(f"timestamp is not a string: {value!r}")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise InvalidMessage(f"bad timestamp {value!r}") from exc
    if parsed.tzinfo is None:
        raise InvalidMessage(f"timestamp without timezone: {value!r}")
    return parsed.astimezone(UTC)


def _number(value: object) -> float | None:
    """A finite number, or None. `bool` is an `int` in Python and must not pass as a number."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _section(event: dict[str, Any], name: str) -> dict[str, Any]:
    payload = event.get("payload")
    raw = payload.get("raw") if isinstance(payload, dict) else None
    message = raw.get("Message") if isinstance(raw, dict) else None
    section = message.get(name) if isinstance(message, dict) else None
    if not isinstance(section, dict):
        raise InvalidMessage(f"raw.Message.{name} is missing")
    return section


# --- position ----------------------------------------------------------------------------


def normalize_position(event: dict[str, Any]) -> PositionRecord | None:
    """Clean a `PositionReport`. Returns None when the position itself is unavailable."""
    report = _section(event, "PositionReport")
    lat, lon = _number(report.get("Latitude")), _number(report.get("Longitude"))
    if lat is None or lon is None:
        raise InvalidMessage("Latitude/Longitude are missing or not numbers")
    if lat == 91.0 or lon == 181.0:  # AIS "not available"
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise InvalidMessage(f"position out of range: lat={lat} lon={lon}")

    sog = _number(report.get("Sog"))
    cog = _number(report.get("Cog"))
    heading = _number(report.get("TrueHeading"))
    status = _number(report.get("NavigationalStatus"))
    message_id = _number(report.get("MessageID"))

    return PositionRecord(
        mmsi=int(event["mmsi"]),
        ts=parse_ts(event.get("occurred_at")),
        lat=lat,
        lon=lon,
        sog_kn=sog if sog is not None and 0.0 <= sog < 102.3 else None,
        cog_deg=cog if cog is not None and 0.0 <= cog < 360.0 else None,
        heading_deg=int(heading) if heading is not None and 0 <= heading <= 359 else None,
        nav_status=int(status) if status is not None and 0 <= status <= 15 else None,
        ship_class="B" if message_id in (18.0, 19.0) else "A",
        source=event["source"],
        event_id=str(event["event_id"]),
    )


# --- static data -------------------------------------------------------------------------

_TYPE_GROUPS: dict[range, str] = {
    range(60, 70): "passenger",
    range(70, 80): "cargo",
    range(80, 90): "tanker",
}
_EXACT_GROUPS = {30: "fishing", 31: "tug", 32: "tug", 52: "tug", 36: "pleasure", 37: "pleasure"}


def ship_type_group(code: int | None) -> str | None:
    """Coarse family of an AIS ship type code (ITU-R M.1371 table 53), used for map colours."""
    if code is None:
        return None
    if code in _EXACT_GROUPS:
        return _EXACT_GROUPS[code]
    for codes, group in _TYPE_GROUPS.items():
        if code in codes:
            return group
    return "other"


def _text(value: object) -> str | None:
    """AIS text fields are padded with '@' (the 6-bit zero) and spaces."""
    if not isinstance(value, str):
        return None
    cleaned = value.replace("@", " ").strip()
    return cleaned or None


def decode_eta(eta: object, occurred_at: datetime) -> datetime | None:
    """AIS carries ETA as month/day/hour/minute with no year.

    The year is the one that puts the ETA at most ~30 days in the past relative to the message:
    a ship reporting "01-05" in December means next January, not eleven months ago.
    """
    if not isinstance(eta, dict):
        return None
    parts = [_number(eta.get(key)) for key in ("Month", "Day", "Hour", "Minute")]
    if any(part is None for part in parts):
        return None
    month, day, hour, minute = (int(part) for part in parts if part is not None)
    # month 0, day 0, hour 24 and minute 60 are the AIS "not available" values.
    if not (1 <= month <= 12 and 1 <= day <= 31 and 0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    for year in (occurred_at.year, occurred_at.year + 1):
        try:
            candidate = datetime(year, month, day, hour, minute, tzinfo=UTC)
        except ValueError:  # e.g. 30 February
            return None
        if candidate >= occurred_at - timedelta(days=30):
            return candidate
    return None


def normalize_static(event: dict[str, Any]) -> StaticRecord:
    """Clean a `ShipStaticData` message."""
    data = _section(event, "ShipStaticData")
    occurred_at = parse_ts(event.get("occurred_at"))

    imo = _number(data.get("ImoNumber"))
    ship_type = _number(data.get("Type"))
    type_code = int(ship_type) if ship_type is not None and 1 <= ship_type <= 99 else None

    dimension = data.get("Dimension")
    dims = dimension if isinstance(dimension, dict) else {}
    a, b, c, d = (_number(dims.get(key)) or 0.0 for key in ("A", "B", "C", "D"))
    draught = _number(data.get("MaximumStaticDraught"))

    return StaticRecord(
        mmsi=int(event["mmsi"]),
        occurred_at=occurred_at,
        imo=int(imo) if imo is not None and imo > 0 else None,
        name=_text(data.get("Name")),
        callsign=_text(data.get("CallSign")),
        ship_type=type_code,
        ship_type_group=ship_type_group(type_code),
        length_m=a + b if a + b > 0 else None,
        beam_m=c + d if c + d > 0 else None,
        draught_m=draught if draught is not None and draught > 0 else None,
        destination=_text(data.get("Destination")),
        eta=decode_eta(data.get("Eta"), occurred_at),
        source=event["source"],
        event_id=str(event["event_id"]),
    )
