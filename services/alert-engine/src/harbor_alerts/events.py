"""Builds the `alert.v1` event from an engine change."""

from __future__ import annotations

import hashlib
from datetime import datetime

from harbor_alerts.model import Change
from harbor_common.envelope import Envelope, format_ts

TOPIC_ALERT = "alert.v1"


def alert_event(change: Change, ingested_at: datetime) -> Envelope:
    a = change.alert
    # Deterministic id: the same change published twice (a replay) is recognisably the same event.
    stamp = format_ts(a.updated_at)
    event_id = hashlib.sha256(f"alert|{a.id}|{change.kind}|{stamp}".encode()).hexdigest()
    return Envelope(
        event_id=event_id,
        event_type="alert",
        schema_version=1,
        source=a.source,  # type: ignore[arg-type]
        occurred_at=a.updated_at,
        ingested_at=ingested_at,
        mmsi=a.mmsi,
        payload={
            "alert_id": a.id,
            "dedup_key": a.dedup_key,
            "type": a.type,
            "severity": a.severity,
            "state": a.state,
            "change": change.kind,
            "mmsi": a.mmsi,
            "other_mmsi": a.other_mmsi,
            "zone_id": a.zone_id,
            "data": a.data,
            "opened_at": format_ts(a.opened_at),
            "updated_at": stamp,
        },
    )
