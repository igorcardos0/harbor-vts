"""Request and response models. They also define the OpenAPI the web app generates types from."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Role = Literal["viewer", "operator", "admin"]
ZoneKind = Literal["channel", "anchorage", "restricted", "port_limits", "berth"]


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    id: str
    email: str
    role: Role


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserOut


class VesselPosition(BaseModel):
    mmsi: int
    lat: float
    lon: float
    sog: float | None = None
    cog: float | None = None
    hdg: int | None = None
    st: int | None = None
    t: int = Field(description="Unix time (seconds) of the position")
    name: str | None = None
    grp: str | None = None
    len: float | None = None


class VesselDetail(BaseModel):
    mmsi: int
    imo: int | None
    name: str | None
    callsign: str | None
    ship_type: int | None
    ship_type_group: str | None
    length_m: float | None
    beam_m: float | None
    draught_m: float | None
    destination: str | None
    eta: datetime | None
    position: VesselPosition | None


class SearchHit(BaseModel):
    mmsi: int
    name: str | None
    imo: int | None
    ship_type_group: str | None


class TrackPoint(BaseModel):
    t: int
    lat: float
    lon: float
    sog: float | None = None
    cog: float | None = None


class Track(BaseModel):
    mmsi: int
    points: list[TrackPoint]


class PlaybackFrame(BaseModel):
    t: int
    items: list[VesselPosition]


class Playback(BaseModel):
    step_s: int
    frames: list[PlaybackFrame]


class ZoneProperties(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: ZoneKind
    speed_limit_kn: float | None = Field(default=None, gt=0, le=60)
    active: bool = True


class ZoneFeatureIn(BaseModel):
    type: Literal["Feature"] = "Feature"
    properties: ZoneProperties
    geometry: dict[str, Any]


class AlertOut(BaseModel):
    id: str
    dedup_key: str
    type: str
    severity: str
    state: str
    mmsi: int | None
    other_mmsi: int | None
    zone_id: str | None
    data: dict[str, Any]
    opened_at: datetime
    updated_at: datetime
    closed_at: datetime | None
    acknowledged_at: datetime | None


class AlertPage(BaseModel):
    items: list[AlertOut]
    next_cursor: str | None


class Stats(BaseModel):
    active_vessels: int
    msgs_per_s: float
    open_alerts: int
