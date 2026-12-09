from datetime import UTC, datetime
from typing import Any

import pytest

from harbor_common.contracts import validate_event
from harbor_common.envelope import build_ais_raw
from harbor_processor.events import position_event, static_event
from harbor_processor.normalize import (
    InvalidMessage,
    decode_eta,
    normalize_position,
    normalize_static,
    ship_type_group,
)

WHEN = datetime(2026, 12, 9, 11, 32, 10, 123000, tzinfo=UTC)


def position_raw(**overrides: Any) -> dict[str, Any]:
    report = {
        "MessageID": 1, "UserID": 710000001, "Latitude": -23.98, "Longitude": -46.3,
        "Sog": 11.9, "Cog": 90.9, "TrueHeading": 85, "NavigationalStatus": 0,
    }  # fmt: skip
    report.update(overrides)
    return {"MessageType": "PositionReport", "Message": {"PositionReport": report}}


def static_raw(**overrides: Any) -> dict[str, Any]:
    data = {
        "UserID": 710000001, "ImoNumber": 9100003, "Name": "SIM VESSEL@@@@", "CallSign": "KOSC4  ",
        "Type": 80, "Dimension": {"A": 120, "B": 80, "C": 16, "D": 16},
        "MaximumStaticDraught": 9.0, "Destination": "BRSSZ@@@",
        "Eta": {"Month": 12, "Day": 10, "Hour": 13, "Minute": 32},
    }  # fmt: skip
    data.update(overrides)
    return {"MessageType": "ShipStaticData", "Message": {"ShipStaticData": data}}


def raw_event(raw: dict[str, Any], msg_type: str = "PositionReport") -> dict[str, Any]:
    return build_ais_raw(
        source="simulator", mmsi=710000001, occurred_at=WHEN, msg_type=msg_type, raw=raw,
        lat=-23.98, lon=-46.3,
    ).to_dict()  # fmt: skip


# -- position ----------------------------------------------------------------------------


def test_a_clean_position_is_mapped_field_by_field() -> None:
    record = normalize_position(raw_event(position_raw()))
    assert record is not None
    assert (record.mmsi, record.ts, record.lat, record.lon) == (710000001, WHEN, -23.98, -46.3)
    assert (record.sog_kn, record.cog_deg, record.heading_deg, record.nav_status) == (
        11.9, 90.9, 85, 0,
    )  # fmt: skip
    assert (record.ship_class, record.source) == ("A", "simulator")


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"Sog": 102.3}, "sog_kn"),  # AIS "not available"
        ({"Sog": 150.0}, "sog_kn"),  # reserved range
        ({"Sog": -1.0}, "sog_kn"),
        ({"Cog": 360.0}, "cog_deg"),
        ({"Cog": 361.0}, "cog_deg"),
        ({"TrueHeading": 511}, "heading_deg"),
        ({"TrueHeading": 360}, "heading_deg"),
        ({"NavigationalStatus": 16}, "nav_status"),
        ({"Sog": None}, "sog_kn"),
        ({"Cog": "fast"}, "cog_deg"),
        ({"Sog": True}, "sog_kn"),  # bool is an int in Python: must not pass for 1.0 knot
    ],
)
def test_unavailable_values_become_null_never_the_sentinel(
    overrides: dict[str, Any], field: str
) -> None:
    record = normalize_position(raw_event(position_raw(**overrides)))
    assert record is not None
    assert getattr(record, field) is None


def test_the_highest_valid_speed_is_kept() -> None:
    record = normalize_position(raw_event(position_raw(Sog=102.2)))
    assert record is not None and record.sog_kn == 102.2


@pytest.mark.parametrize("overrides", [{"Latitude": 91.0}, {"Longitude": 181.0}])
def test_a_message_without_a_position_is_discarded(overrides: dict[str, Any]) -> None:
    assert normalize_position(raw_event(position_raw(**overrides))) is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"Latitude": 90.5},
        {"Longitude": -200.0},
        {"Latitude": None},
        {"Longitude": "x"},
        {"Latitude": float("nan")},
    ],
)
def test_a_broken_position_is_invalid_not_discarded(overrides: dict[str, Any]) -> None:
    with pytest.raises(InvalidMessage):
        normalize_position(raw_event(position_raw(**overrides)))


@pytest.mark.parametrize("raw", [{}, {"Message": {}}, {"Message": {"PositionReport": "x"}}])
def test_a_missing_report_is_invalid(raw: dict[str, Any]) -> None:
    with pytest.raises(InvalidMessage):
        normalize_position(raw_event(raw))


def test_class_b_is_detected_from_the_message_id() -> None:
    record = normalize_position(raw_event(position_raw(MessageID=18)))
    assert record is not None and record.ship_class == "B"


# -- static ------------------------------------------------------------------------------


def test_static_data_is_cleaned_and_dimensions_are_summed() -> None:
    record = normalize_static(raw_event(static_raw(), "ShipStaticData"))
    assert record.name == "SIM VESSEL"  # '@' padding removed
    assert (record.callsign, record.destination) == ("KOSC4", "BRSSZ")
    assert (record.imo, record.ship_type, record.ship_type_group) == (9100003, 80, "tanker")
    assert (record.length_m, record.beam_m, record.draught_m) == (200.0, 32.0, 9.0)
    assert record.eta == datetime(2026, 12, 10, 13, 32, tzinfo=UTC)


def test_static_unavailable_values_become_null() -> None:
    raw = static_raw(
        ImoNumber=0, Name="@@@@", CallSign="", Type=0, Dimension={"A": 0, "B": 0, "C": 0, "D": 0},
        MaximumStaticDraught=0.0, Destination="@@@@@@@@",
        Eta={"Month": 0, "Day": 0, "Hour": 24, "Minute": 60},
    )  # fmt: skip
    record = normalize_static(raw_event(raw, "ShipStaticData"))
    assert (record.imo, record.name, record.callsign, record.destination) == (None,) * 4
    assert (record.ship_type, record.ship_type_group) == (None, None)
    assert (record.length_m, record.beam_m, record.draught_m, record.eta) == (None,) * 4


def test_static_without_a_section_is_invalid() -> None:
    with pytest.raises(InvalidMessage):
        normalize_static(raw_event({"Message": {}}, "ShipStaticData"))


@pytest.mark.parametrize(
    ("code", "group"),
    [
        (None, None), (30, "fishing"), (31, "tug"), (52, "tug"), (36, "pleasure"),
        (60, "passenger"), (69, "passenger"), (70, "cargo"), (79, "cargo"), (80, "tanker"),
        (89, "tanker"), (50, "other"), (90, "other"), (99, "other"),
    ],
)  # fmt: skip
def test_ship_type_groups(code: int | None, group: str | None) -> None:
    assert ship_type_group(code) == group


@pytest.mark.parametrize(
    ("eta", "expected"),
    [
        (
            {"Month": 12, "Day": 31, "Hour": 23, "Minute": 59},
            datetime(2026, 12, 31, 23, 59, tzinfo=UTC),
        ),
        # No year in AIS: January seen from December is next January.
        ({"Month": 1, "Day": 5, "Hour": 8, "Minute": 0}, datetime(2027, 1, 5, 8, 0, tzinfo=UTC)),
        # Within 30 days in the past still counts as this year (a vessel running late).
        ({"Month": 12, "Day": 1, "Hour": 0, "Minute": 0}, datetime(2026, 12, 1, 0, 0, tzinfo=UTC)),
        ({"Month": 2, "Day": 30, "Hour": 1, "Minute": 0}, None),  # no such date
        ({"Month": 13, "Day": 1, "Hour": 1, "Minute": 0}, None),
        ({"Month": 12, "Day": 10}, None),
        ("tomorrow", None),
        (None, None),
    ],
)  # fmt: skip
def test_eta_year_is_inferred(eta: object, expected: datetime | None) -> None:
    assert decode_eta(eta, WHEN) == expected


# -- derived events ----------------------------------------------------------------------


def test_derived_events_match_their_contracts() -> None:
    position = normalize_position(raw_event(position_raw(Sog=102.3, TrueHeading=511)))
    static = normalize_static(raw_event(static_raw(), "ShipStaticData"))
    assert position is not None
    validate_event(position_event(position).to_dict())
    validate_event(static_event(static).to_dict())


def test_the_derived_event_id_is_stable_and_distinct_from_the_raw_one() -> None:
    event = raw_event(position_raw())
    record = normalize_position(event)
    assert record is not None
    first, second = position_event(record), position_event(record)
    assert first.event_id == second.event_id != event["event_id"]
