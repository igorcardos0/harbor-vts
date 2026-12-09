"""The alert rules, as a pure state machine (no I/O, no wall clock).

Time comes only from the data: the engine's clock is the newest position timestamp it has seen.
That makes it deterministic in tests and correct when old data is replayed.

Every rule follows the same life cycle (docs/DOMINIO.md, "Deduplicação"):
  * a condition that holds creates the alert, or refreshes the open one with the same key;
  * the alert closes by itself once the condition has been absent for `close_after_s`.
"""

from __future__ import annotations

import copy
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from shapely.geometry import Point

from harbor_alerts.geo import METERS_PER_NM, Kinematics, cpa_tcpa, distance_m
from harbor_alerts.model import (
    Alert,
    AlertType,
    Change,
    Position,
    Severity,
    Zone,
    alert_id,
)

# Close passes are normal in confined waters (a channel, an anchorage, alongside a berth): the
# collision rule is not applied between two vessels that are both in such an area. The speed and
# zone rules still apply there.
CONFINED_KINDS = frozenset({"channel", "anchorage", "berth"})


@dataclass(frozen=True, slots=True)
class Config:
    moving_kn: float = 0.5  # below this a vessel is "stopped" (no CPA)
    cpa_search_nm: float = 6.0  # only pairs closer than this are examined
    cpa_alert_nm: float = 0.5
    cpa_high_nm: float = 0.2
    tcpa_alert_s: float = 20 * 60
    tcpa_high_s: float = 6 * 60
    speed_readings: int = 2  # consecutive readings above the limit before alerting
    lost_after_s: float = 180.0  # silence before "AIS lost"
    lost_min_sog_kn: float = 1.0  # only vessels that were really moving
    close_after_s: float = 120.0
    refresh_s: float = 15.0  # how often an unchanged open alert is re-published
    max_report_age_s: float = 90.0  # older reports are not used for CPA
    forget_after_s: float = 30 * 60  # silent vessels are dropped from memory
    grid_deg: float = 0.1  # ~6 NM: the spatial grid cell for candidate pairs


@dataclass(slots=True)
class _Vessel:
    p: Position
    inside: set[str] = field(default_factory=set)  # restricted zones it is currently in
    confined: bool = False  # inside a channel, anchorage or berth right now
    over_limit: dict[str, int] = field(default_factory=dict)  # zone id -> consecutive readings


class AlertEngine:
    def __init__(self, config: Config | None = None) -> None:
        self.cfg = config or Config()
        self.clock: datetime | None = None
        self._zones: list[Zone] = []
        self._vessels: dict[int, _Vessel] = {}
        self._open: dict[str, Alert] = {}

    # -- inputs ---------------------------------------------------------------------------
    def set_zones(self, zones: list[Zone]) -> None:
        self._zones = zones
        known = {z.id for z in zones}
        for v in self._vessels.values():
            v.inside &= known
            v.over_limit = {z: n for z, n in v.over_limit.items() if z in known}

    def load_open(self, alerts: list[Alert]) -> None:
        """Alerts that were open when the engine started: keep managing them, do not duplicate.
        Their `last_seen` is set on the first sweep, so they get a full grace period."""
        for alert in alerts:
            alert.last_seen = None
            alert.last_emit = alert.updated_at
            self._open[alert.dedup_key] = alert

    @property
    def open_alerts(self) -> dict[str, Alert]:
        return self._open

    @property
    def vessels(self) -> int:
        return len(self._vessels)

    # -- position-driven rules (zones, speed) ----------------------------------------------
    def on_position(self, p: Position) -> list[Change]:
        known = self._vessels.get(p.mmsi)
        if known is not None and p.t < known.p.t:
            return []  # late message: never go back in time
        if self.clock is None or p.t > self.clock:
            self.clock = p.t
        state = known or _Vessel(p)
        state.p = p
        self._vessels[p.mmsi] = state

        changes: list[Change] = []
        point = Point(p.lon, p.lat)
        state.confined = False
        for zone in self._zones:
            inside = bool(zone.geometry.contains(point))
            if inside and zone.kind in CONFINED_KINDS:
                state.confined = True
            if zone.kind == "restricted":
                changes += self._zone_events(state, zone, inside, p.t)
            if zone.speed_limit_kn is not None:
                changes += self._speed_rule(state, zone, inside, p.t)
        return changes

    def _zone_events(self, v: _Vessel, zone: Zone, inside: bool, now: datetime) -> list[Change]:
        changes: list[Change] = []
        was_inside = zone.id in v.inside
        key = f"zone_entry:{v.p.mmsi}:{zone.id}"
        if inside:
            v.inside.add(zone.id)
            data = {"zone": zone.name, "lat": v.p.lat, "lon": v.p.lon, "sog_kn": v.p.sog_kn}
            changes += self._touch(key, "zone_entry", "high", v.p, None, zone.id, data, now)
        else:
            v.inside.discard(zone.id)
            if was_inside:  # the exit is a one-off event, closed by the timeout like the others
                data = {"zone": zone.name, "lat": v.p.lat, "lon": v.p.lon}
                exit_key = f"zone_exit:{v.p.mmsi}:{zone.id}"
                changes += self._touch(exit_key, "zone_exit", "info", v.p, None, zone.id, data, now)
        return changes

    def _speed_rule(self, v: _Vessel, zone: Zone, inside: bool, now: datetime) -> list[Change]:
        limit = zone.speed_limit_kn
        sog = v.p.sog_kn
        if limit is None or not inside or sog is None or sog <= limit:
            v.over_limit.pop(zone.id, None)
            return []
        count = v.over_limit.get(zone.id, 0) + 1
        v.over_limit[zone.id] = count
        if count < self.cfg.speed_readings:
            return []  # one noisy reading is not an alert
        data = {"zone": zone.name, "sog_kn": sog, "limit_kn": limit}
        key = f"speed_limit:{v.p.mmsi}:{zone.id}"
        return self._touch(key, "speed_limit", "medium", v.p, None, zone.id, data, now)

    # -- time-driven rules (CPA, AIS lost, auto-close) -------------------------------------
    def sweep(self, now: datetime | None = None) -> list[Change]:
        """Run the rules that need a look at all vessels together. Call it every few seconds."""
        if now is not None and (self.clock is None or now > self.clock):
            self.clock = now
        if self.clock is None:
            return []
        now = self.clock
        for alert in self._open.values():
            if alert.last_seen is None:
                alert.last_seen = now  # alerts loaded at startup: grace period starts now

        self._hold_zone_entries(now)
        changes = self._collision_rule(now) + self._lost_rule(now)
        changes += self._close_stale(now)
        self._forget_silent(now)
        return changes

    def _hold_zone_entries(self, now: datetime) -> None:
        """A vessel sitting inside a restricted zone keeps its alert open even if it reports
        rarely (a moored Class A vessel reports every 3 minutes, longer than the close timeout)."""
        for alert in self._open.values():
            if alert.type != "zone_entry" or alert.zone_id is None:
                continue
            v = self._vessels.get(alert.mmsi)
            if v is not None and alert.zone_id in v.inside:
                alert.last_seen = now

    def _collision_rule(self, now: datetime) -> list[Change]:
        cfg = self.cfg
        grid: dict[tuple[int, int], list[_Vessel]] = defaultdict(list)
        for v in self._vessels.values():
            p = v.p
            age = (now - p.t).total_seconds()
            if p.sog_kn is None or p.cog_deg is None or p.sog_kn < cfg.moving_kn:
                continue
            if age > cfg.max_report_age_s:
                continue
            grid[(math.floor(p.lat / cfg.grid_deg), math.floor(p.lon / cfg.grid_deg))].append(v)

        search_m = cfg.cpa_search_nm * METERS_PER_NM
        changes: list[Change] = []
        for (row, col), cell in grid.items():
            for a in cell:
                # Own cell and the 8 neighbours; `a < b` makes every pair visited exactly once.
                for dr in (-1, 0, 1):
                    for dc in (-1, 0, 1):
                        for b in grid.get((row + dr, col + dc), ()):
                            if a.p.mmsi >= b.p.mmsi:
                                continue
                            changes += self._check_pair(a, b, now, search_m)
        return changes

    def _check_pair(self, va: _Vessel, vb: _Vessel, now: datetime, search_m: float) -> list[Change]:
        a, b = va.p, vb.p
        cfg = self.cfg
        if distance_m(a.lat, a.lon, b.lat, b.lon) > search_m:
            return []
        if va.confined and vb.confined:
            return []
        assert a.sog_kn is not None and a.cog_deg is not None  # filtered by the grid
        assert b.sog_kn is not None and b.cog_deg is not None
        ka = Kinematics(a.lat, a.lon, a.sog_kn, a.cog_deg, (now - a.t).total_seconds())
        kb = Kinematics(b.lat, b.lon, b.sog_kn, b.cog_deg, (now - b.t).total_seconds())
        result = cpa_tcpa(ka, kb)
        if result is None:
            return []  # parallel: TCPA is undefined
        cpa_m, tcpa_s = result
        if not (0 < tcpa_s <= cfg.tcpa_alert_s) or cpa_m > cfg.cpa_alert_nm * METERS_PER_NM:
            return []
        high = cpa_m <= cfg.cpa_high_nm * METERS_PER_NM and tcpa_s <= cfg.tcpa_high_s
        severity: Severity = "high" if high else "medium"
        data = {
            "cpa_nm": round(cpa_m / METERS_PER_NM, 3),
            "tcpa_min": round(tcpa_s / 60, 2),
            "distance_nm": round(distance_m(a.lat, a.lon, b.lat, b.lon) / METERS_PER_NM, 2),
        }
        key = f"cpa:{a.mmsi}:{b.mmsi}"  # MMSIs in ascending order: one key per pair
        return self._touch(key, "collision_risk", severity, a, b.mmsi, None, data, now)

    def _lost_rule(self, now: datetime) -> list[Change]:
        cfg = self.cfg
        changes: list[Change] = []
        for v in self._vessels.values():
            p = v.p
            silent = (now - p.t).total_seconds()
            if silent < cfg.lost_after_s or silent >= cfg.forget_after_s:
                continue
            if p.sog_kn is None or p.sog_kn <= cfg.lost_min_sog_kn:
                continue  # a moored vessel going quiet is normal
            data = {
                "silent_s": int(silent),
                "last_lat": p.lat,
                "last_lon": p.lon,
                "last_sog_kn": p.sog_kn,
                "last_seen": p.t.isoformat(),
            }
            changes += self._touch(
                f"ais_lost:{p.mmsi}", "ais_lost", "medium", p, None, None, data, now
            )
        return changes

    def _close_stale(self, now: datetime) -> list[Change]:
        changes: list[Change] = []
        limit = timedelta(seconds=self.cfg.close_after_s)
        for key, alert in list(self._open.items()):
            if alert.last_seen is not None and now - alert.last_seen >= limit:
                alert.state = "closed"
                alert.closed_at = now
                alert.updated_at = now
                del self._open[key]
                changes.append(Change("closed", copy.copy(alert)))
        return changes

    def _forget_silent(self, now: datetime) -> None:
        limit = self.cfg.forget_after_s
        for mmsi in [m for m, v in self._vessels.items() if (now - v.p.t).total_seconds() > limit]:
            del self._vessels[mmsi]

    # -- alert life cycle ------------------------------------------------------------------
    def _touch(
        self,
        key: str,
        kind: AlertType,
        severity: Severity,
        p: Position,
        other_mmsi: int | None,
        zone_id: str | None,
        data: dict[str, Any],
        now: datetime,
    ) -> list[Change]:
        """The condition holds right now: open the alert, or refresh the one already open."""
        alert = self._open.get(key)
        if alert is None:
            alert = Alert(
                id=alert_id(key, now),
                dedup_key=key,
                type=kind,
                severity=severity,
                mmsi=p.mmsi,
                other_mmsi=other_mmsi,
                zone_id=zone_id,
                data=data,
                opened_at=now,
                updated_at=now,
                source=p.source,
                last_seen=now,
                last_emit=now,
            )
            self._open[key] = alert
            return [Change("opened", copy.copy(alert))]

        alert.last_seen = now
        alert.data = data
        escalated = severity != alert.severity
        alert.severity = severity
        due = (
            alert.last_emit is None or (now - alert.last_emit).total_seconds() >= self.cfg.refresh_s
        )
        if not (escalated or due):
            return []
        alert.updated_at = now
        alert.last_emit = now
        return [Change("updated", copy.copy(alert))]
