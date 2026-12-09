from __future__ import annotations

import pytest
from alert_factories import M_PER_DEG_LAT, at, nm_north, pos, zone

from harbor_alerts.engine import AlertEngine, Config
from harbor_alerts.geo import METERS_PER_NM
from harbor_alerts.model import Alert, Change

INSIDE = (-24.0, -46.3)
OUTSIDE = (-24.0, -46.0)


def kinds(changes: list[Change]) -> list[tuple[str, str]]:
    return [(c.kind, c.alert.type) for c in changes]


# -- collision risk ----------------------------------------------------------------------------


def head_on(
    engine: AlertEngine, seconds: float, gap_nm: float, cpa_offset_nm: float = 0.0
) -> list[Change]:
    """A goes north, B goes south on a parallel track `cpa_offset_nm` east, `gap_nm` apart."""
    offset_deg = cpa_offset_nm * METERS_PER_NM / (M_PER_DEG_LAT * 0.9135)  # cos(24°)
    changes = engine.on_position(pos(1, seconds, -24.0, -46.3, 10, 0))
    changes += engine.on_position(
        pos(2, seconds, nm_north(-24.0, gap_nm), -46.3 + offset_deg, 10, 180)
    )
    return changes + engine.sweep()


def test_collision_course_raises_one_alert_with_the_expected_cpa_and_tcpa() -> None:
    engine = AlertEngine()
    changes = head_on(engine, 0, gap_nm=4.0, cpa_offset_nm=0.1)
    (change,) = [c for c in changes if c.alert.type == "collision_risk"]
    a = change.alert
    assert change.kind == "opened" and (a.mmsi, a.other_mmsi) == (1, 2)
    assert a.dedup_key == "cpa:1:2"
    assert a.data["cpa_nm"] == pytest.approx(0.1, rel=0.02)
    assert a.data["tcpa_min"] == pytest.approx(4.0 / 20 * 60, rel=0.02)  # 12 min
    assert a.severity == "medium"  # tcpa is still above 6 minutes


def test_the_same_pair_detected_ten_times_is_one_open_alert() -> None:
    engine = AlertEngine()
    opened = 0
    for second in range(0, 10):
        # keep re-detecting with fresh reports of the same two vessels
        changes = head_on(engine, second, gap_nm=4.0 - second * 0.0056, cpa_offset_nm=0.1)
        opened += sum(c.kind == "opened" for c in changes)
    assert opened == 1
    assert len(engine.open_alerts) == 1


def test_severity_escalates_when_the_encounter_gets_close() -> None:
    engine = AlertEngine()
    first = head_on(engine, 0, gap_nm=4.0, cpa_offset_nm=0.1)
    assert first[0].alert.severity == "medium"
    # 3 minutes later the gap is 1 NM (tcpa 3 min, cpa 0.1 NM): high
    later = head_on(engine, 180, gap_nm=1.0, cpa_offset_nm=0.1)
    updated = [c for c in later if c.alert.type == "collision_risk"]
    assert [c.kind for c in updated] == ["updated"] and updated[0].alert.severity == "high"


def test_parallel_vessels_raise_nothing() -> None:
    engine = AlertEngine()
    engine.on_position(pos(1, 0, -24.0, -46.30, 10, 0))
    engine.on_position(pos(2, 0, -24.0, -46.295, 10, 0))
    assert engine.sweep() == []


def test_vessels_moving_apart_raise_nothing() -> None:
    engine = AlertEngine()
    engine.on_position(pos(1, 0, -24.0, -46.3, 10, 180))
    engine.on_position(pos(2, 0, nm_north(-24.0, 1), -46.3, 10, 0))
    assert engine.sweep() == []


def test_a_far_miss_raises_nothing() -> None:
    engine = AlertEngine()
    assert head_on(engine, 0, gap_nm=4.0, cpa_offset_nm=0.8) == []  # passes 0.8 NM: above the 0.5


def test_tcpa_beyond_the_horizon_raises_nothing() -> None:
    # Slow vessels 5.5 NM apart, 2 kn each, closing at 4 kn: TCPA is 82 minutes, beyond the 20.
    engine = AlertEngine()
    engine.on_position(pos(1, 0, -24.0, -46.3, 2, 0))
    engine.on_position(pos(2, 0, nm_north(-24.0, 5.5), -46.3, 2, 180))
    assert engine.sweep() == []


def test_a_stopped_vessel_is_not_a_collision_candidate() -> None:
    engine = AlertEngine()
    engine.on_position(pos(1, 0, -24.0, -46.3, 0.1, 0))
    engine.on_position(pos(2, 0, nm_north(-24.0, 1), -46.3, 10, 180))
    assert engine.sweep() == []


def test_the_alert_closes_after_two_minutes_without_the_condition() -> None:
    engine = AlertEngine()
    head_on(engine, 0, gap_nm=4.0, cpa_offset_nm=0.1)
    # The vessels diverge from now on (they passed each other): no more detections.
    engine.on_position(pos(1, 60, -24.0, -46.3, 10, 180))
    engine.on_position(pos(2, 60, nm_north(-24.0, 4), -46.3, 10, 0))
    assert engine.sweep(at(60)) == []  # condition absent for 60 s: still open
    closed = engine.sweep(at(125))
    assert [(c.kind, c.alert.state) for c in closed] == [("closed", "closed")]
    assert closed[0].alert.closed_at == at(125) and not engine.open_alerts


def test_a_closed_alert_that_returns_is_a_new_alert() -> None:
    engine = AlertEngine()
    first = head_on(engine, 0, gap_nm=4.0, cpa_offset_nm=0.1)
    engine.sweep(at(200))  # nothing refreshed it: closes
    again = head_on(engine, 300, gap_nm=4.0, cpa_offset_nm=0.1)
    new = [c for c in again if c.kind == "opened"]
    assert len(new) == 1 and new[0].alert.id != first[0].alert.id


# -- speed -------------------------------------------------------------------------------------


def test_speed_above_the_limit_needs_two_consecutive_readings() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="channel", limit=10.0)])
    assert engine.on_position(pos(7, 0, *INSIDE, sog=18)) == []  # one noisy reading
    changes = engine.on_position(pos(7, 10, *INSIDE, sog=18))
    assert kinds(changes) == [("opened", "speed_limit")]
    assert changes[0].alert.data == {"zone": "zone z1", "sog_kn": 18, "limit_kn": 10.0}


def test_one_slow_reading_resets_the_speed_count() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="channel", limit=10.0)])
    engine.on_position(pos(7, 0, *INSIDE, sog=18))
    engine.on_position(pos(7, 10, *INSIDE, sog=8))  # back under the limit
    assert engine.on_position(pos(7, 20, *INSIDE, sog=18)) == []  # counting starts over


def test_the_speed_limit_only_applies_inside_the_zone() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="channel", limit=10.0)])
    for second in (0, 10, 20):
        assert engine.on_position(pos(7, second, *OUTSIDE, sog=18)) == []


def test_staying_fast_updates_the_same_alert() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="channel", limit=10.0)])
    opened = 0
    for second in range(0, 100, 10):
        opened += sum(
            c.kind == "opened" for c in engine.on_position(pos(7, second, *INSIDE, sog=18))
        )
    assert opened == 1


# -- restricted zones --------------------------------------------------------------------------


def test_entering_a_restricted_zone_raises_a_high_alert_and_leaving_an_info_event() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="restricted")])
    assert engine.on_position(pos(5, 0, *OUTSIDE)) == []
    entry = engine.on_position(pos(5, 10, *INSIDE))
    assert [(c.kind, c.alert.type, c.alert.severity) for c in entry] == [
        ("opened", "zone_entry", "high")
    ]
    exit_ = engine.on_position(pos(5, 20, *OUTSIDE))
    assert [(c.kind, c.alert.type, c.alert.severity) for c in exit_] == [
        ("opened", "zone_exit", "info")
    ]


def test_a_vessel_first_seen_inside_a_restricted_zone_raises_the_alert() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="restricted")])
    assert kinds(engine.on_position(pos(5, 0, *INSIDE))) == [("opened", "zone_entry")]


def test_other_zone_kinds_do_not_alert_on_entry() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="anchorage")])
    assert engine.on_position(pos(5, 0, *INSIDE)) == []


def test_entry_and_exit_alerts_close_by_themselves() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="restricted")])
    engine.on_position(pos(5, 0, *INSIDE))
    engine.on_position(pos(5, 10, *OUTSIDE))
    closed = engine.sweep(at(10 + 130))
    assert sorted(c.alert.type for c in closed) == ["zone_entry", "zone_exit"]
    assert all(c.kind == "closed" for c in closed)


def test_a_vessel_that_stays_inside_keeps_its_alert_even_if_it_reports_rarely() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="restricted")])
    engine.on_position(pos(5, 0, *INSIDE, sog=0.0))
    # a moored Class A vessel reports every 3 minutes: longer than the 2-minute close timeout
    assert engine.sweep(at(60)) == []
    assert engine.sweep(at(170)) == []
    assert "zone_entry:5:z1" in engine.open_alerts


def test_removing_a_zone_stops_its_rules() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="restricted")])
    engine.on_position(pos(5, 0, *OUTSIDE))
    engine.set_zones([])
    assert engine.on_position(pos(5, 10, *INSIDE)) == []


# -- AIS lost ----------------------------------------------------------------------------------


def test_a_moving_vessel_that_goes_silent_raises_ais_lost() -> None:
    engine = AlertEngine()
    engine.on_position(pos(9, 0, *OUTSIDE, sog=10))
    assert engine.sweep(at(120)) == []  # 2 min: still within the limit
    changes = engine.sweep(at(200))
    assert kinds(changes) == [("opened", "ais_lost")]
    assert changes[0].alert.data["silent_s"] == 200


def test_a_moored_vessel_going_quiet_is_normal() -> None:
    engine = AlertEngine()
    engine.on_position(pos(9, 0, *OUTSIDE, sog=0.2))
    assert engine.sweep(at(900)) == []


def test_ais_lost_closes_once_the_vessel_reports_again() -> None:
    engine = AlertEngine()
    engine.on_position(pos(9, 0, *OUTSIDE, sog=10))
    engine.sweep(at(200))
    engine.on_position(pos(9, 210, *OUTSIDE, sog=10))
    assert engine.sweep(at(215)) == []  # condition gone, grace period running
    closed = engine.sweep(at(215 + 125))
    assert kinds(closed) == [("closed", "ais_lost")]


def test_a_vessel_silent_for_a_very_long_time_is_forgotten() -> None:
    engine = AlertEngine()
    engine.on_position(pos(9, 0, *OUTSIDE, sog=10))
    engine.sweep(at(200))
    engine.sweep(at(3600))
    assert engine.vessels == 0 and not engine.open_alerts


# -- robustness --------------------------------------------------------------------------------


def test_a_late_message_is_ignored() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="restricted")])
    engine.on_position(pos(5, 100, *OUTSIDE))
    assert engine.on_position(pos(5, 50, *INSIDE)) == []


def test_the_clock_follows_the_data_not_the_wall_clock() -> None:
    engine = AlertEngine()
    assert engine.sweep() == [] and engine.clock is None
    engine.on_position(pos(5, 30, *OUTSIDE))
    assert engine.clock == at(30)


def test_alerts_loaded_at_startup_get_a_grace_period_and_are_not_duplicated() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="restricted")])
    old = Alert(
        id="old", dedup_key="zone_entry:5:z1", type="zone_entry", severity="high", mmsi=5,
        other_mmsi=None, zone_id="z1", data={}, opened_at=at(-3600), updated_at=at(-3600),
    )  # fmt: skip
    engine.load_open([old])
    engine.on_position(pos(5, 0, *INSIDE))  # the vessel is still there
    assert all(c.kind != "opened" for c in engine.on_position(pos(5, 10, *INSIDE)))
    assert engine.sweep(at(10)) == []  # not closed on the first sweep
    assert engine.open_alerts["zone_entry:5:z1"].id == "old"


def test_alert_ids_are_deterministic() -> None:
    first = AlertEngine()
    second = AlertEngine()
    for engine in (first, second):
        engine.set_zones([zone(kind="restricted")])
    a = first.on_position(pos(5, 0, *INSIDE))[0].alert.id
    b = second.on_position(pos(5, 0, *INSIDE))[0].alert.id
    assert a == b


def test_unchanged_alerts_are_republished_only_every_refresh_interval() -> None:
    engine = AlertEngine(Config(refresh_s=15))
    engine.set_zones([zone(kind="channel", limit=10.0)])
    emitted = 0
    for second in range(0, 61, 5):
        emitted += len(engine.on_position(pos(7, second, *INSIDE, sog=18)))
    # opened at the 2nd reading (5 s), then refreshed at 20, 35, 50
    assert emitted == 4


def test_two_alerts_at_once_from_a_crowded_scene_stay_independent() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="restricted", bounds=(-46.01, -24.01, -45.99, -23.99))])
    changes = head_on(engine, 0, gap_nm=4.0, cpa_offset_nm=0.1)
    changes += engine.on_position(pos(3, 0, *OUTSIDE, sog=0))  # OUTSIDE is inside this zone
    assert sorted(c.alert.type for c in changes) == ["collision_risk", "zone_entry"]


# -- confined waters ---------------------------------------------------------------------------


def test_no_collision_alert_when_both_vessels_are_in_a_channel() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="channel", bounds=(-46.4, -24.2, -46.2, -23.8))])
    assert head_on(engine, 0, gap_nm=4.0, cpa_offset_nm=0.1) == []


def test_a_vessel_in_the_channel_and_one_outside_still_raise_the_alert() -> None:
    engine = AlertEngine()
    # the channel only covers the southern vessel: the other one is in open water
    engine.set_zones([zone(kind="channel", bounds=(-46.4, -24.2, -46.2, -23.99))])
    changes = head_on(engine, 0, gap_nm=4.0, cpa_offset_nm=0.1)
    assert [c.alert.type for c in changes] == ["collision_risk"]


def test_the_speed_rule_still_applies_in_confined_waters() -> None:
    engine = AlertEngine()
    engine.set_zones([zone(kind="channel", limit=10.0)])
    engine.on_position(pos(7, 0, *INSIDE, sog=18))
    assert kinds(engine.on_position(pos(7, 10, *INSIDE, sog=18))) == [("opened", "speed_limit")]
