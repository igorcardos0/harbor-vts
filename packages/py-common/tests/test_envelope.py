from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from harbor_common.envelope import build_ais_raw, format_ts, make_event_id

T0 = datetime(2026, 12, 9, 11, 32, 10, 123000, tzinfo=UTC)
BASE = {
    "source": "simulator",
    "mmsi": 710000001,
    "occurred_at": T0,
    "lat": -23.98123,
    "lon": -46.30012,
    "msg_type": "PositionReport",
}


def test_event_id_matches_documented_recipe() -> None:
    # Recomputed independently with hashlib on the string
    # "simulator|710000001|2026-12-09T11:32:10.123Z|-23.981230|-46.300120|PositionReport".
    # If this fails, the recipe in docs/EVENTOS.md changed: every consumer's idempotency breaks.
    assert make_event_id(**BASE) == (
        "ea4223b92a5c8759d7ab8092c438ef3b12445d5ff0b260cdf7711ff7e2c6b940"
    )


def test_event_id_without_position_for_static_messages() -> None:
    event_id = make_event_id(**{**BASE, "lat": None, "lon": None, "msg_type": "ShipStaticData"})
    assert event_id == "a59651faf57e7d2a8246dabe19de97e2174614ba99c686abe2c39c3a2995ccbd"


def test_event_id_is_stable_for_the_same_message() -> None:
    assert make_event_id(**BASE) == make_event_id(**BASE)


@pytest.mark.parametrize(
    "change",
    [
        {"source": "aisstream"},
        {"mmsi": 710000002},
        {"occurred_at": T0 + timedelta(milliseconds=1)},
        {"lat": -23.98124},
        {"lon": -46.30013},
        {"msg_type": "ShipStaticData"},
    ],
)
def test_event_id_changes_when_any_field_changes(change: dict[str, object]) -> None:
    assert make_event_id(**{**BASE, **change}) != make_event_id(**BASE)  # type: ignore[arg-type]


def test_event_id_ignores_timezone_spelling_of_the_same_instant() -> None:
    brt = T0.astimezone(timezone(timedelta(hours=-3)))
    assert make_event_id(**{**BASE, "occurred_at": brt}) == make_event_id(**BASE)  # type: ignore[arg-type]


def test_event_id_ignores_float_noise_below_a_decimetre() -> None:
    noisy = {**BASE, "lat": -23.98123 + 1e-9, "lon": -46.30012 - 1e-9}
    assert make_event_id(**noisy) == make_event_id(**BASE)  # type: ignore[arg-type]


def test_event_id_ignores_sub_millisecond_precision() -> None:
    later = T0 + timedelta(microseconds=400)
    assert make_event_id(**{**BASE, "occurred_at": later}) == make_event_id(**BASE)  # type: ignore[arg-type]


def test_format_ts_is_canonical_utc_millis() -> None:
    assert format_ts(T0) == "2026-12-09T11:32:10.123Z"
    assert format_ts(T0.replace(microsecond=0)) == "2026-12-09T11:32:10.000Z"


def test_format_ts_rejects_naive_datetimes() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        format_ts(datetime(2026, 12, 9, 11, 32, 10))


def test_build_ais_raw_produces_the_documented_shape() -> None:
    ingested = T0 + timedelta(milliseconds=327)
    envelope = build_ais_raw(
        source="simulator",
        mmsi=710000001,
        occurred_at=T0,
        msg_type="PositionReport",
        raw={"MessageType": "PositionReport"},
        lat=-23.98123,
        lon=-46.30012,
        ingested_at=ingested,
    )
    assert envelope.to_dict() == {
        "event_id": "ea4223b92a5c8759d7ab8092c438ef3b12445d5ff0b260cdf7711ff7e2c6b940",
        "event_type": "ais.raw",
        "schema_version": 1,
        "source": "simulator",
        "occurred_at": "2026-12-09T11:32:10.123Z",
        "ingested_at": "2026-12-09T11:32:10.450Z",
        "mmsi": 710000001,
        "payload": {"msg_type": "PositionReport", "raw": {"MessageType": "PositionReport"}},
    }


def test_to_json_bytes_roundtrips_and_is_compact() -> None:
    envelope = build_ais_raw(
        source="simulator", mmsi=710000001, occurred_at=T0, msg_type="PositionReport", raw={}
    )
    data = envelope.to_json_bytes()
    assert b" " not in data
    assert data.startswith(b'{"event_id":')


def test_envelope_rejects_invalid_mmsi_and_naive_timestamps() -> None:
    with pytest.raises(ValidationError):
        build_ais_raw(source="simulator", mmsi=0, occurred_at=T0, msg_type="PositionReport", raw={})
    with pytest.raises(ValidationError):
        build_ais_raw(
            source="simulator",
            mmsi=1_000_000_000,
            occurred_at=T0,
            msg_type="PositionReport",
            raw={},
        )
    with pytest.raises(ValueError, match="timezone-aware"):
        build_ais_raw(
            source="simulator",
            mmsi=710000001,
            occurred_at=datetime(2026, 12, 9),
            msg_type="PositionReport",
            raw={},
        )
