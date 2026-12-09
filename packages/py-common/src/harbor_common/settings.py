"""Environment-driven configuration shared by the Python services (see .env.example)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BeforeValidator, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# (south, west, north, east) in WGS84 degrees.
BBox = tuple[float, float, float, float]


def _parse_bbox(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return tuple(float(part) for part in value.split(","))
        except ValueError as exc:
            raise ValueError("AIS_BBOX must be 'south,west,north,east' in decimal degrees") from exc
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Kafka. Containers use kafka:9092; from the host use localhost:9094.
    kafka_bootstrap: str = "localhost:9094"

    # AIS source
    ais_source: Literal["simulator", "aisstream"] = "simulator"
    aisstream_api_key: SecretStr = SecretStr("")
    # NoDecode: pydantic-settings would otherwise try to parse the env value as JSON.
    ais_bbox: Annotated[BBox, NoDecode, BeforeValidator(_parse_bbox)] = (
        -24.10,
        -46.45,
        -23.85,
        -46.20,
    )

    # Simulator
    # At least 4: the forced scenarios (collision pair, speeder, lost signal) are always present.
    sim_vessels: int = Field(default=300, ge=4, le=5000)
    sim_seed: int = 42
    # Virtual start time. Unset = now. Fix it for reproducible event_ids (tests, E2E).
    sim_start: AwareDatetime | None = None
    # Virtual seconds per wall-clock second (1 = real time).
    sim_speed: float = Field(default=1.0, gt=0, le=600)

    # Observability / behaviour
    log_level: str = "INFO"
    validate_contracts: bool = True

    @model_validator(mode="after")
    def _check_bbox(self) -> Settings:
        south, west, north, east = self.ais_bbox
        if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
            raise ValueError("AIS_BBOX must satisfy south < north and west < east, within WGS84")
        return self

    def virtual_start(self, now: datetime) -> datetime:
        return self.sim_start or now
