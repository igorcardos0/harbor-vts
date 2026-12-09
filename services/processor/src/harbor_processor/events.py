"""Builds the derived events (`vessel.position.v1`, `vessel.static.v1`) from clean records."""

from __future__ import annotations

from datetime import UTC, datetime

from harbor_common.envelope import Envelope, format_ts, make_event_id
from harbor_processor.normalize import PositionRecord, StaticRecord

TOPIC_POSITION = "vessel.position.v1"
TOPIC_STATIC = "vessel.static.v1"


def position_event(record: PositionRecord, ingested_at: datetime | None = None) -> Envelope:
    """The event id is derived from the same fields as the raw one, so a reprocessed message
    produces the same derived id and downstream consumers can drop the repeat."""
    return Envelope(
        event_id=make_event_id(
            source=record.source,
            mmsi=record.mmsi,
            occurred_at=record.ts,
            lat=record.lat,
            lon=record.lon,
            msg_type="vessel.position",
        ),
        event_type="vessel.position",
        schema_version=1,
        source=record.source,
        occurred_at=record.ts,
        ingested_at=ingested_at or datetime.now(UTC),
        mmsi=record.mmsi,
        payload={
            "lat": record.lat,
            "lon": record.lon,
            "sog_kn": record.sog_kn,
            "cog_deg": record.cog_deg,
            "heading_deg": record.heading_deg,
            "nav_status": record.nav_status,
            "ship_class": record.ship_class,
        },
    )


def static_event(record: StaticRecord, ingested_at: datetime | None = None) -> Envelope:
    return Envelope(
        event_id=make_event_id(
            source=record.source,
            mmsi=record.mmsi,
            occurred_at=record.occurred_at,
            lat=None,
            lon=None,
            msg_type="vessel.static",
        ),
        event_type="vessel.static",
        schema_version=1,
        source=record.source,
        occurred_at=record.occurred_at,
        ingested_at=ingested_at or datetime.now(UTC),
        mmsi=record.mmsi,
        payload={
            "imo": record.imo,
            "name": record.name,
            "callsign": record.callsign,
            "ship_type": record.ship_type,
            "ship_type_group": record.ship_type_group,
            "length_m": record.length_m,
            "beam_m": record.beam_m,
            "draught_m": record.draught_m,
            "destination": record.destination,
            "eta": None if record.eta is None else format_ts(record.eta),
        },
    )
