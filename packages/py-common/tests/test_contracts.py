from datetime import UTC, datetime
from typing import Any

import pytest

from harbor_common.contracts import ContractViolation, validate_event
from harbor_common.envelope import build_ais_raw


def _valid() -> dict[str, Any]:
    return build_ais_raw(
        source="simulator",
        mmsi=710000001,
        occurred_at=datetime(2026, 12, 9, 11, 32, 10, 123000, tzinfo=UTC),
        msg_type="PositionReport",
        raw={"MessageType": "PositionReport"},
        lat=-23.98,
        lon=-46.3,
    ).to_dict()


def test_valid_event_passes() -> None:
    validate_event(_valid())


def test_static_data_message_type_passes() -> None:
    event = _valid()
    event["payload"]["msg_type"] = "ShipStaticData"
    validate_event(event)


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda e: e.pop("event_id"), "event_id"),
        (lambda e: e.update(event_id="not-a-sha256"), "event_id"),
        (lambda e: e.update(source="radar"), "source"),
        (lambda e: e.update(mmsi=0), "mmsi"),
        (lambda e: e.update(mmsi=1_000_000_000), "mmsi"),
        (lambda e: e.update(occurred_at="2026-12-09 11:32:10"), "occurred_at"),
        (lambda e: e.update(unexpected="field"), "unexpected"),
        (lambda e: e["payload"].update(msg_type="BaseStationReport"), "msg_type"),
        (lambda e: e["payload"].pop("raw"), "raw"),
        (lambda e: e["payload"].update(extra=1), "extra"),
    ],
)
def test_invalid_events_are_rejected(mutate: Any, expected: str) -> None:
    event = _valid()
    mutate(event)
    with pytest.raises(ContractViolation, match=expected):
        validate_event(event)


def test_unknown_event_type_or_version_is_rejected() -> None:
    event = _valid()
    event["schema_version"] = 2
    with pytest.raises(ContractViolation, match="no contract registered"):
        validate_event(event)

    event = _valid()
    event["event_type"] = "something.else"
    with pytest.raises(ContractViolation, match="no contract registered"):
        validate_event(event)


@pytest.mark.parametrize("source", ["simulator", "aisstream", "digitraffic"])
def test_every_supported_source_is_accepted(source: str) -> None:
    event = _valid()
    event["source"] = source
    validate_event(event)
