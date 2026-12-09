"""The source-independent shape of an AIS message inside the ingestor."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

MsgType = Literal["PositionReport", "ShipStaticData"]


@dataclass(frozen=True)
class AisMessage:
    """One AIS message, from the simulator or from AISStream.

    `raw` keeps the original AISStream-shaped JSON untouched; the other fields are what the
    envelope (and its deterministic event_id) is built from.
    """

    mmsi: int
    occurred_at: datetime
    msg_type: MsgType
    raw: dict[str, Any]
    lat: float | None
    lon: float | None
