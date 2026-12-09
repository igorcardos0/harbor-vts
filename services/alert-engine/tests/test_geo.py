import math

import pytest
from alert_factories import nm_north

from harbor_alerts.geo import METERS_PER_NM, Kinematics, cpa_tcpa, velocity


def test_velocity_components() -> None:
    east = velocity(10, 90)
    assert east[0] == pytest.approx(5.144, abs=0.001) and east[1] == pytest.approx(0, abs=1e-9)
    north = velocity(10, 0)
    assert north[1] == pytest.approx(5.144, abs=0.001) and north[0] == pytest.approx(0, abs=1e-9)


def test_head_on_collision_course() -> None:
    # A is 4 NM south of B; A goes north at 10 kn, B goes south at 10 kn: closing at 20 kn.
    a = Kinematics(-24.0, -46.3, 10, 0)
    b = Kinematics(nm_north(-24.0, 4), -46.3, 10, 180)
    cpa, tcpa = cpa_tcpa(a, b)  # type: ignore[misc]
    assert cpa == pytest.approx(0, abs=5)
    assert tcpa == pytest.approx(4 / 20 * 3600, rel=0.01)  # 12 minutes


def test_symmetric_crossing_is_a_collision_at_the_crossing_point() -> None:
    # A goes north, B goes west; both are 2 NM from the point where the tracks cross, at 10 kn:
    # they reach it together after 2 NM / 10 kn = 12 minutes, so CPA is ~0 and TCPA 720 s.
    a = Kinematics(-24.0, -46.3, 10, 0)
    b_lat = nm_north(-24.0, 2.0)
    b_lon = -46.3 + (2.0 * METERS_PER_NM) / (111_194.9 * math.cos(math.radians(-24.0)))
    b = Kinematics(b_lat, b_lon, 10, 270)
    result = cpa_tcpa(a, b)
    assert result is not None
    cpa, tcpa = result
    assert tcpa == pytest.approx(12 * 60, rel=0.01)
    assert cpa < 20  # metres


def test_parallel_vessels_have_no_tcpa() -> None:
    a = Kinematics(-24.0, -46.3, 10, 0)
    b = Kinematics(-24.0, -46.29, 10, 0)
    assert cpa_tcpa(a, b) is None


def test_diverging_vessels_have_negative_tcpa() -> None:
    a = Kinematics(-24.0, -46.3, 10, 180)  # heading south
    b = Kinematics(nm_north(-24.0, 1), -46.3, 10, 0)  # already north of A, heading north
    result = cpa_tcpa(a, b)
    assert result is not None and result[1] < 0


def test_report_age_moves_both_vessels_to_the_same_instant() -> None:
    # Same geometry as the head-on case, but A's report is 60 s old: it has sailed 0.167 NM on.
    fresh = cpa_tcpa(
        Kinematics(-24.0, -46.3, 10, 0), Kinematics(nm_north(-24.0, 4), -46.3, 10, 180)
    )
    aged = cpa_tcpa(
        Kinematics(-24.0, -46.3, 10, 0, age_s=60), Kinematics(nm_north(-24.0, 4), -46.3, 10, 180)
    )
    assert fresh is not None and aged is not None
    assert aged[1] < fresh[1]  # 60 s older report: they are closer, so TCPA is smaller
