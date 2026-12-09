"""Standard event envelope shared by every Kafka topic (see docs/EVENTOS.md)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Source = Literal["aisstream", "digitraffic", "simulator"]


def format_ts(value: datetime) -> str:
    """Format an aware datetime as UTC with millisecond precision and a trailing Z.

    A single canonical form matters: the event_id is a hash of this string, so two
    spellings of the same instant must not produce two different ids.
    """
    if value.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    utc = value.astimezone(UTC)
    return f"{utc:%Y-%m-%dT%H:%M:%S}.{utc.microsecond // 1000:03d}Z"


def _coord(value: float | None) -> str:
    # Fixed 6 decimals (~0.1 m) so float repr noise cannot change the id.
    return "" if value is None else f"{value:.6f}"


def make_event_id(
    *,
    source: str,
    mmsi: int,
    occurred_at: datetime,
    lat: float | None,
    lon: float | None,
    msg_type: str,
) -> str:
    """Deterministic id: sha256(source|mmsi|occurred_at|lat|lon|msg_type).

    The same AIS message received twice (two stations, a reconnect, a replay) yields
    the same id. Consumers rely on this to be idempotent.
    """
    parts = [source, str(mmsi), format_ts(occurred_at), _coord(lat), _coord(lon), msg_type]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


class Envelope(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: str
    event_type: str
    schema_version: int = Field(default=1, ge=1)
    source: Source
    occurred_at: AwareDatetime
    ingested_at: AwareDatetime
    mmsi: int = Field(ge=1, le=999_999_999)
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Wire representation (what is validated against the JSON Schema)."""
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "schema_version": self.schema_version,
            "source": self.source,
            "occurred_at": format_ts(self.occurred_at),
            "ingested_at": format_ts(self.ingested_at),
            "mmsi": self.mmsi,
            "payload": self.payload,
        }

    def to_json_bytes(self) -> bytes:
        return json.dumps(self.to_dict(), separators=(",", ":"), allow_nan=False).encode("utf-8")


def build_ais_raw(
    *,
    source: Source,
    mmsi: int,
    occurred_at: datetime,
    msg_type: str,
    raw: dict[str, Any],
    lat: float | None = None,
    lon: float | None = None,
    ingested_at: datetime | None = None,
) -> Envelope:
    """Wrap a raw AIS message into an `ais.raw` v1 envelope."""
    return Envelope(
        event_id=make_event_id(
            source=source,
            mmsi=mmsi,
            occurred_at=occurred_at,
            lat=lat,
            lon=lon,
            msg_type=msg_type,
        ),
        event_type="ais.raw",
        schema_version=1,
        source=source,
        occurred_at=occurred_at,
        ingested_at=ingested_at or datetime.now(UTC),
        mmsi=mmsi,
        payload={"msg_type": msg_type, "raw": raw},
    )
