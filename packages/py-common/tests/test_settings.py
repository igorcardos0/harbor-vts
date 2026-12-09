from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from harbor_common.settings import Settings


def make(**env: str) -> Settings:
    return Settings(_env_file=None, **env)  # type: ignore[call-arg]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "KAFKA_BOOTSTRAP",
        "AIS_SOURCE",
        "AISSTREAM_API_KEY",
        "AIS_BBOX",
        "SIM_VESSELS",
        "SIM_SEED",
        "SIM_START",
        "SIM_SPEED",
    ):
        monkeypatch.delenv(name, raising=False)


def test_defaults_use_the_simulator_and_the_santos_bbox() -> None:
    settings = make()
    assert settings.ais_source == "simulator"
    assert settings.ais_bbox is None  # unset: the source decides
    assert settings.bbox == (-24.10, -46.45, -23.85, -46.20)
    assert settings.sim_vessels == 300
    assert settings.sim_seed == 42
    assert settings.validate_contracts is True


def test_env_vars_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KAFKA_BOOTSTRAP", "kafka:9092")
    monkeypatch.setenv("SIM_VESSELS", "1000")
    monkeypatch.setenv("SIM_START", "2026-12-09T12:00:00Z")
    settings = make()
    assert settings.kafka_bootstrap == "kafka:9092"
    assert settings.sim_vessels == 1000
    assert settings.sim_start == datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def test_bbox_is_parsed_from_the_env_string(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIS_BBOX", "-24.10,-46.45,-23.85,-46.20")
    assert make().bbox == (-24.10, -46.45, -23.85, -46.20)


@pytest.mark.parametrize(
    "bbox",
    ["-23.85,-46.45,-24.10,-46.20", "-24.1,-46.2,-23.85,-46.45", "1,2,3", "a,b,c,d", "-91,0,0,1"],
)
def test_invalid_bbox_is_rejected(monkeypatch: pytest.MonkeyPatch, bbox: str) -> None:
    monkeypatch.setenv("AIS_BBOX", bbox)
    with pytest.raises(ValidationError):
        make()


@pytest.mark.parametrize("vessels", ["0", "3", "5001", "-1"])  # min 4: forced scenarios
def test_vessel_count_is_bounded(monkeypatch: pytest.MonkeyPatch, vessels: str) -> None:
    monkeypatch.setenv("SIM_VESSELS", vessels)
    with pytest.raises(ValidationError):
        make()


def test_api_key_is_never_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AISSTREAM_API_KEY", "super-secret-key")
    settings = make()
    assert settings.aisstream_api_key.get_secret_value() == "super-secret-key"
    assert "super-secret-key" not in repr(settings)
    assert "super-secret-key" not in str(settings)


def test_each_source_has_its_own_default_area(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIS_SOURCE", "digitraffic")
    south, west, north, east = make().bbox
    # Gulf of Finland, nowhere near Santos: Digitraffic only covers Finnish waters.
    assert 59 < south < north < 61 and 22 < west < east < 29


def test_explicit_bbox_overrides_the_source_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIS_SOURCE", "digitraffic")
    monkeypatch.setenv("AIS_BBOX", "60.0,24.5,60.3,25.5")
    assert make().bbox == (60.0, 24.5, 60.3, 25.5)
