"""Environment-driven configuration shared by the Python services (see .env.example)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BeforeValidator, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# (south, west, north, east) in WGS84 degrees.
BBox = tuple[float, float, float, float]

SANTOS_BBOX: BBox = (-24.10, -46.45, -23.85, -46.20)
# Digitraffic only covers Finnish waters, so Santos would filter everything out.
HELSINKI_BBOX: BBox = (59.6, 23.0, 60.6, 28.0)  # Gulf of Finland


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

    # Database. Containers use postgres:5432; from the host use localhost:5432.
    database_url: str = "postgresql+asyncpg://harbor:harbor@localhost:5432/harbor"

    # API
    jwt_secret: SecretStr = SecretStr("change-me")
    jwt_ttl_hours: int = Field(default=8, ge=1, le=72)  # one shift
    # Public read-only sessions (`POST /auth/guest`) so visitors can look around without an account.
    guest_login: bool = False
    guest_ttl_hours: int = Field(default=2, ge=1, le=24)
    ws_flush_ms: int = Field(default=1000, ge=50, le=10_000)
    # Comma separated origins allowed to call the API from a browser (the Vite dev server).
    cors_origins: str = "http://localhost:5173"

    # AIS source
    ais_source: Literal["simulator", "aisstream", "digitraffic"] = "simulator"
    aisstream_api_key: SecretStr = SecretStr("")
    # Unset = the default area of the chosen source (see `bbox`).
    # NoDecode: pydantic-settings would otherwise try to parse the env value as JSON.
    ais_bbox: Annotated[BBox | None, NoDecode, BeforeValidator(_parse_bbox)] = None

    # Simulator
    # At least 4: the forced scenarios (collision pair, speeder, lost signal) are always present.
    sim_vessels: int = Field(default=40, ge=4, le=5000)
    sim_seed: int = 42
    # Virtual start time. Unset = now. Fix it for reproducible event_ids (tests, E2E).
    sim_start: AwareDatetime | None = None
    # Virtual seconds per wall-clock second (1 = real time).
    sim_speed: float = Field(default=1.0, gt=0, le=600)

    # Observability / behaviour
    log_level: str = "INFO"
    validate_contracts: bool = True
    # Each worker serves Prometheus metrics on its own port (see harbor_common.metrics.PORTS).
    metrics_enabled: bool = True

    @property
    def bbox(self) -> BBox:
        """The area to ingest: AIS_BBOX if set, otherwise the default of the source."""
        if self.ais_bbox is not None:
            return self.ais_bbox
        return HELSINKI_BBOX if self.ais_source == "digitraffic" else SANTOS_BBOX

    @model_validator(mode="after")
    def _check_bbox(self) -> Settings:
        south, west, north, east = self.bbox
        if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
            raise ValueError("AIS_BBOX must satisfy south < north and west < east, within WGS84")
        return self

    @property
    def asyncpg_dsn(self) -> str:
        """`database_url` without the SQLAlchemy driver suffix, as asyncpg expects it."""
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)

    def virtual_start(self, now: datetime) -> datetime:
        return self.sim_start or now
