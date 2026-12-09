from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

AlertType = Literal["zone_entry", "zone_exit", "speed_limit", "collision_risk", "ais_lost"]
Severity = Literal["info", "medium", "high"]
ChangeKind = Literal["opened", "updated", "closed"]

_NAMESPACE = uuid.UUID("5f0b1a52-7c1e-4a39-9d66-0d9d4d3b6a11")


def alert_id(dedup_key: str, opened_at: datetime) -> str:
    """Deterministic: re-detecting the same alert after a restart or a replay gives the same id,
    so writing it again updates the row instead of creating a duplicate."""
    return str(uuid.uuid5(_NAMESPACE, f"{dedup_key}|{opened_at.isoformat()}"))


@dataclass(slots=True)
class Position:
    mmsi: int
    t: datetime
    lat: float
    lon: float
    sog_kn: float | None
    cog_deg: float | None
    source: str = "simulator"


@dataclass(slots=True)
class Zone:
    id: str
    name: str
    kind: str
    speed_limit_kn: float | None
    geometry: Any  # a shapely prepared polygon (kept as Any: shapely has no type stubs here)


@dataclass(slots=True)
class Alert:
    id: str
    dedup_key: str
    type: AlertType
    severity: Severity
    mmsi: int
    other_mmsi: int | None
    zone_id: str | None
    data: dict[str, Any]
    opened_at: datetime
    updated_at: datetime
    state: Literal["open", "closed"] = "open"
    closed_at: datetime | None = None
    source: str = "simulator"
    # Engine bookkeeping (not persisted): when the condition was last true / last published.
    last_seen: datetime | None = field(default=None, repr=False)
    last_emit: datetime | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class Change:
    kind: ChangeKind
    alert: Alert
