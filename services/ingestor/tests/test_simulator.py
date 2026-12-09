import hashlib
import math
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from harbor_common.contracts import validate_event
from harbor_common.envelope import build_ais_raw
from harbor_ingestor.geo import KNOT_MS, NM_M
from harbor_ingestor.messages import AisMessage
from harbor_ingestor.simulator import SCENARIO_COUNT, Simulator

START = datetime(2026, 12, 9, 12, 0, 0, tzinfo=UTC)


def run(seed: int = 42, vessels: int = 300, seconds: int = 1800) -> list[AisMessage]:
    return Simulator(seed=seed, vessels=vessels, start=START).advance_to(
        START + timedelta(seconds=seconds)
    )


def by_name(
    messages: list[AisMessage], name: str, msg_type: str = "PositionReport"
) -> list[AisMessage]:
    return [m for m in messages if m.raw["MetaData"]["ShipName"] == name and m.msg_type == msg_type]


def elapsed(message: AisMessage) -> float:
    return (message.occurred_at - START).total_seconds()


def position(message: AisMessage) -> dict[str, float]:
    return message.raw["Message"]["PositionReport"]  # type: ignore[no-any-return]


# -- determinism ---------------------------------------------------------------------------


def test_same_seed_gives_identical_output() -> None:
    assert run(seed=42, seconds=900) == run(seed=42, seconds=900)


def test_different_seed_gives_different_output() -> None:
    assert run(seed=1, seconds=900) != run(seed=2, seconds=900)


def test_output_does_not_depend_on_how_time_is_sliced() -> None:
    whole = run(seconds=1200)

    sim = Simulator(seed=42, vessels=300, start=START)
    sliced: list[AisMessage] = []
    for second in range(7, 1207, 7):  # 7 s slices, ending past the 1200 s mark
        sliced.extend(sim.advance_to(START + timedelta(seconds=second)))
    sliced = [m for m in sliced if elapsed(m) <= 1200]

    assert sliced == whole


def test_adding_vessels_does_not_change_existing_ones() -> None:
    small = {m.mmsi: m for m in run(vessels=50, seconds=60) if m.msg_type == "PositionReport"}
    large = {m.mmsi: m for m in run(vessels=100, seconds=60) if m.msg_type == "PositionReport"}
    common = small.keys() & large.keys()
    assert len(common) >= 40
    assert all(small[mmsi] == large[mmsi] for mmsi in common)


def test_output_is_identical_across_processes_with_different_hash_seeds() -> None:
    code = (
        "import hashlib\n"
        "from datetime import UTC, datetime, timedelta\n"
        "from harbor_ingestor.simulator import Simulator\n"
        "s = datetime(2026, 12, 9, 12, tzinfo=UTC)\n"
        "msgs = Simulator(seed=42, vessels=50, start=s).advance_to(s + timedelta(minutes=10))\n"
        "print(hashlib.sha256(repr(msgs).encode()).hexdigest())\n"
    )
    digests = {
        subprocess.run(
            [sys.executable, "-c", code],
            env={**os.environ, "PYTHONHASHSEED": hash_seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        for hash_seed in ("0", "1", "12345")
    }
    assert len(digests) == 1


def test_golden_event_ids_for_the_e2e_seed() -> None:
    """The E2E suite relies on seed 42 producing these exact events.

    If this fails after an intentional change to the simulator, update the digest AND check
    the Playwright tests that look for SIM-COLLISION-A.
    """
    envelopes = [
        build_ais_raw(
            source="simulator",
            mmsi=m.mmsi,
            occurred_at=m.occurred_at,
            msg_type=m.msg_type,
            raw=m.raw,
            lat=m.lat,
            lon=m.lon,
        )
        for m in run(seed=42, vessels=50, seconds=600)
    ]
    digest = hashlib.sha256("".join(e.event_id for e in envelopes).encode()).hexdigest()
    assert len(envelopes) == 1996
    assert digest == GOLDEN_DIGEST


GOLDEN_DIGEST = "e2bb076ee062647f98e21b0bf611a7e72f8e80bad2a835ba0284254dca43d892"


# -- construction --------------------------------------------------------------------------


def test_requires_room_for_the_forced_scenarios() -> None:
    with pytest.raises(ValueError, match="at least"):
        Simulator(seed=1, vessels=SCENARIO_COUNT - 1, start=START)


def test_start_must_be_timezone_aware() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        Simulator(seed=1, vessels=10, start=datetime(2026, 12, 9))


def test_fleet_has_the_requested_size_and_unique_mmsis() -> None:
    sim = Simulator(seed=42, vessels=300, start=START)
    messages = sim.advance_to(START + timedelta(minutes=10))
    mmsis = {m.mmsi for m in messages if m.msg_type == "PositionReport"}
    assert sim.vessel_count == 300
    assert len(mmsis) == 300
    assert all(1 <= mmsi <= 999_999_999 for mmsi in mmsis)


# -- message content -----------------------------------------------------------------------


def test_every_message_is_a_valid_ais_raw_event() -> None:
    for m in run(vessels=100, seconds=900):
        envelope = build_ais_raw(
            source="simulator",
            mmsi=m.mmsi,
            occurred_at=m.occurred_at,
            msg_type=m.msg_type,
            raw=m.raw,
            lat=m.lat,
            lon=m.lon,
        )
        validate_event(envelope.to_dict())


def test_position_reports_are_physically_plausible() -> None:
    reports = [m for m in run(seconds=1800) if m.msg_type == "PositionReport"]
    assert len(reports) > 5000
    for m in reports:
        p = position(m)
        assert -24.15 <= p["Latitude"] <= -23.85
        assert -46.50 <= p["Longitude"] <= -46.15
        assert 0 <= p["Sog"] <= 22
        assert 0 <= p["Cog"] < 360
        assert 0 <= p["TrueHeading"] < 360
        assert p["NavigationalStatus"] in {0, 1, 5}
        assert p["UserID"] == m.mmsi == m.raw["MetaData"]["MMSI"]
        assert (p["Latitude"], p["Longitude"]) == (m.lat, m.lon)


def test_traffic_covers_underway_anchored_and_moored_vessels() -> None:
    statuses = {
        position(m)["NavigationalStatus"]
        for m in run(seconds=3600)
        if m.msg_type == "PositionReport"
    }
    assert statuses == {0, 1, 5}


def test_stationary_vessels_report_zero_speed() -> None:
    for m in run(seconds=1800):
        if m.msg_type == "PositionReport" and position(m)["NavigationalStatus"] in (1, 5):
            # Real AIS shows 0.0-0.3 kn of GPS drift on a stopped vessel.
            assert position(m)["Sog"] <= 0.3


def test_static_data_carries_the_vessel_identity() -> None:
    messages = run(seconds=720)
    static = by_name(messages, "SIM-COLLISION-A", "ShipStaticData")
    assert len(static) == 2  # every 6 minutes
    assert elapsed(static[1]) - elapsed(static[0]) == 360
    data = static[0].raw["Message"]["ShipStaticData"]
    assert data["Name"] == "SIM-COLLISION-A"
    assert data["Type"] == 70
    assert data["Dimension"]["A"] + data["Dimension"]["B"] == 200  # length overall
    assert data["Dimension"]["C"] + data["Dimension"]["D"] == 32  # beam
    assert data["Destination"] == "BRSSZ"
    assert static[0].lat is None and static[0].lon is None


def test_report_cadence_follows_ais_rules() -> None:
    messages = run(seconds=1200)

    def gaps(name: str) -> set[float]:
        times = [elapsed(m) for m in by_name(messages, name)]
        return {round(b - a, 3) for a, b in zip(times, times[1:], strict=False)}

    assert gaps("SIM-COLLISION-A") == {10.0}  # 12 kn: every 10 s
    assert gaps("SIM-SPEEDER") == {6.0}  # above 14 kn: every 6 s

    anchored = {
        m.mmsi
        for m in messages
        if m.msg_type == "PositionReport" and position(m)["NavigationalStatus"] == 1
    }
    sample = next(iter(sorted(anchored)))
    times = [
        elapsed(m)
        for m in messages
        if m.mmsi == sample
        and m.msg_type == "PositionReport"
        and position(m)["NavigationalStatus"] == 1
    ]
    assert len(times) >= 3
    assert {round(b - a) for a, b in zip(times, times[1:], strict=False)} == {180}


# -- forced scenarios ----------------------------------------------------------------------


def _enu(lat: float, lon: float, lat0: float, lon0: float) -> tuple[float, float]:
    return (
        (lon - lon0) * math.cos(math.radians(lat0)) * 111_320.0,
        (lat - lat0) * 111_320.0,
    )


def _cpa_tcpa(a: AisMessage, b: AisMessage) -> tuple[float, float]:
    """CPA (NM) and TCPA (min) from two position reports, as in docs/DOMINIO.md."""
    pa, pb = position(a), position(b)
    lat0, lon0 = pa["Latitude"], pa["Longitude"]
    ax, ay = _enu(pa["Latitude"], pa["Longitude"], lat0, lon0)
    bx, by = _enu(pb["Latitude"], pb["Longitude"], lat0, lon0)

    def velocity(p: dict[str, float]) -> tuple[float, float]:
        speed, cog = p["Sog"] * KNOT_MS, math.radians(p["Cog"])
        return speed * math.sin(cog), speed * math.cos(cog)

    (avx, avy), (bvx, bvy) = velocity(pa), velocity(pb)
    dpx, dpy, dvx, dvy = bx - ax, by - ay, bvx - avx, bvy - avy
    tcpa = -(dpx * dvx + dpy * dvy) / (dvx**2 + dvy**2)
    cpa = math.hypot(dpx + dvx * tcpa, dpy + dvy * tcpa)
    return cpa / NM_M, tcpa / 60.0


def test_collision_pair_is_on_a_collision_course() -> None:
    messages = run(seconds=120)
    a = by_name(messages, "SIM-COLLISION-A")[-1]
    b = by_name(messages, "SIM-COLLISION-B")[-1]

    cpa_nm, tcpa_min = _cpa_tcpa(a, b)

    # Built to cross ~0.1 NM apart, 15 min after the start (minus the ~2 min already elapsed).
    assert 12.0 <= tcpa_min <= 14.5
    assert cpa_nm <= 0.2


def test_collision_pair_really_gets_close() -> None:
    messages = run(seconds=1200)
    a_reports = by_name(messages, "SIM-COLLISION-A")
    b_reports = by_name(messages, "SIM-COLLISION-B")

    def nearest_b(a: AisMessage) -> AisMessage:
        return min(b_reports, key=lambda b: abs(elapsed(b) - elapsed(a)))

    separations = []
    for a in a_reports:
        b = nearest_b(a)
        if abs(elapsed(a) - elapsed(b)) <= 5:  # reports are not simultaneous
            pa, pb = position(a), position(b)
            separations.append(
                math.hypot(*_enu(pa["Latitude"], pa["Longitude"], pb["Latitude"], pb["Longitude"]))
            )
    # 5 s of skew at ~17 kn of closing speed is ~45 m of error: well inside the margin.
    assert min(separations) / NM_M < 0.25


def test_speeder_runs_at_18_knots_inside_the_channel() -> None:
    reports = by_name(run(seconds=600), "SIM-SPEEDER")
    assert len(reports) > 50
    for m in reports:
        assert 17.0 <= position(m)["Sog"] <= 19.0
        assert -24.02 <= position(m)["Latitude"] <= -23.93


def test_lost_signal_vessel_goes_silent_and_comes_back() -> None:
    reports = by_name(run(seconds=1500), "SIM-LOSTSIGNAL")
    times = [elapsed(m) for m in reports]

    assert max(t for t in times if t < 600) < 300
    assert not any(300 <= t < 1200 for t in times)
    assert min(t for t in times if t >= 1200) < 1210

    before, after = (
        [m for m in reports if elapsed(m) < 300][-1],
        [m for m in reports if elapsed(m) >= 1200][0],
    )
    jump_m = math.hypot(
        *_enu(
            position(after)["Latitude"],
            position(after)["Longitude"],
            position(before)["Latitude"],
            position(before)["Longitude"],
        )
    )
    # It kept sailing at ~10 kn while silent: ~15 min is ~4.6 km.
    assert 4_000 <= jump_m <= 5_300
