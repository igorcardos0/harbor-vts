"""Builders for raw Kafka records used by the processor tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from harbor_common.envelope import build_ais_raw

# "Now", not a fixed date: the processor creates partitions around the real current day.
T0 = datetime.now(UTC).replace(microsecond=0)


def position_value(
    mmsi: int = 710000001, seconds: int = 0, *, lat: float = -23.98, **report: Any
) -> bytes:
    body = {
        "MessageID": 1, "UserID": mmsi, "Latitude": lat, "Longitude": -46.3,
        "Sog": 10.0, "Cog": 90.0, "TrueHeading": 85, "NavigationalStatus": 0,
    }  # fmt: skip
    body.update(report)
    return build_ais_raw(
        source="simulator", mmsi=mmsi, occurred_at=T0 + timedelta(seconds=seconds),
        msg_type="PositionReport", lat=lat, lon=-46.3,
        raw={"MessageType": "PositionReport", "Message": {"PositionReport": body}},
    ).to_json_bytes()  # fmt: skip


def static_value(mmsi: int = 710000001) -> bytes:
    body = {
        "UserID": mmsi, "ImoNumber": 9100003, "Name": "SIM", "CallSign": "KOSC4", "Type": 80,
        "Dimension": {"A": 120, "B": 80, "C": 16, "D": 16}, "MaximumStaticDraught": 9.0,
        "Destination": "BRSSZ", "Eta": {"Month": 12, "Day": 10, "Hour": 13, "Minute": 0},
    }  # fmt: skip
    return build_ais_raw(
        source="simulator", mmsi=mmsi, occurred_at=T0, msg_type="ShipStaticData",
        raw={"MessageType": "ShipStaticData", "Message": {"ShipStaticData": body}},
    ).to_json_bytes()  # fmt: skip


def record(value: bytes, offset: int = 0, partition: int = 0, mmsi: int = 710000001) -> Any:
    return SimpleNamespace(
        topic="ais.raw.v1", partition=partition, offset=offset, key=str(mmsi).encode(), value=value
    )
