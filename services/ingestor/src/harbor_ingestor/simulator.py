"""Deterministic AIS traffic simulator for the Port of Santos.

Why it is built this way (this is what makes E2E tests and demos reproducible):

* **Virtual time.** Messages carry the simulated instant, never the wall clock. The same
  `(seed, vessels, start)` always yields byte-identical messages, hence identical event_ids.
* **Event scheduling.** Each vessel's next report sits in a heap. `advance_to(t)` pops every
  event due up to `t`, so the output does not depend on how the caller slices time:
  `advance_to(+1 s)` x 600 and `advance_to(+600 s)` return the same messages.
* **One RNG per vessel**, seeded from `(seed, index)`. Adding vessels never changes the
  noise of the existing ones, and every report draws the same number of random values,
  so a vessel's stream does not depend on what it happened to be doing.

Messages use the AISStream JSON layout (`PositionReport`, `ShipStaticData`) so the processor
handles the simulator and the real feed identically. The documented fields are the ones under
`Message.<type>`; the `MetaData` block follows what the live stream is known to send but its
exact shape is not documented by AISStream, so consumers must not depend on it for the
position (use `Message.PositionReport.Latitude/Longitude`).
"""

from __future__ import annotations

import heapq
import math
import random
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from harbor_ingestor import santos
from harbor_ingestor.geo import KNOT_MS, NM_M, Route, destination
from harbor_ingestor.messages import AisMessage

SCENARIO_COUNT = 4

MOVING_INTERVAL_MS = 10_000
FAST_INTERVAL_MS = 6_000  # AIS reports faster above 14 knots
FAST_THRESHOLD_KN = 14.0
STATIONARY_INTERVAL_MS = 180_000
STATIC_INTERVAL_MS = 360_000
# The first static message of each vessel goes out right at the start, so a map opened a few
# seconds after launch already shows names and sizes (not only after up to 6 minutes).
STATIC_FIRST_MS = 5_000
LANE_FADE_M = 800.0

GPS_SIGMA_M = 5.0
STEP_MS = 5_000  # integration step cap while sailing
SLOWDOWN_M = 600.0  # vessels slow down over the last 600 m before a stop
FOREVER_MS = 10**15
METERS_PER_DEG_LAT = 111_320.0

STATUS_UNDERWAY = 0
STATUS_ANCHORED = 1
STATUS_MOORED = 5

SHIP_TYPE_PASSENGER = 60
SHIP_TYPE_CARGO = 70
SHIP_TYPE_TANKER = 80


@dataclass(eq=False)
class _Vessel:
    idx: int
    rng: random.Random
    mmsi: int
    name: str
    ship_type: int
    length_m: int
    beam_m: int
    draught_m: float
    imo: int
    callsign: str
    destination: str
    eta: datetime
    route: Route
    speed_factor: float = 1.0
    ramp: bool = True
    dwell_at_start_ms: int = 0
    dwell_at_end_ms: int = 0
    start_status: int = STATUS_ANCHORED
    end_status: int = STATUS_MOORED
    silent_window_ms: tuple[int, int] | None = None
    # Lateral offset to starboard of the direction of travel, in metres: ships keep to the right,
    # so opposing traffic does not run down the very same line (COLREG rule 9/10 in spirit).
    lane_offset_m: float = 0.0
    # mutable state
    s: float = 0.0
    direction: int = 1
    dwell_until_ms: int | None = None
    dwell_status: int = STATUS_UNDERWAY
    last_ms: int = 0
    last_cog: float = field(init=False, default=0.0)

    def __post_init__(self) -> None:
        self.refresh_cog()

    def refresh_cog(self) -> None:
        """Point the vessel along its route at the current position and direction."""
        _, _, bearing, _ = self.route.locate(self.s)
        self.last_cog = bearing if self.direction > 0 else (bearing + 180.0) % 360.0

    # -- kinematics -------------------------------------------------------------------
    @property
    def stationary(self) -> bool:
        return self.dwell_until_ms is not None

    def _remaining_m(self) -> float:
        return self.route.length_m - self.s if self.direction > 0 else self.s

    def speed_ms(self) -> float:
        seg = self.route.segment_at(self.s)
        speed_kn = self.route.segment_speeds_kn[seg] * self.speed_factor
        if self.ramp:
            dwell_ahead = self.dwell_at_end_ms if self.direction > 0 else self.dwell_at_start_ms
            remaining = self._remaining_m()
            if dwell_ahead > 0 and remaining < SLOWDOWN_M:
                speed_kn *= max(0.2, remaining / SLOWDOWN_M)
        return speed_kn * KNOT_MS

    def advance(self, to_ms: int) -> None:
        cursor = self.last_ms
        while cursor < to_ms:
            if self.dwell_until_ms is not None:
                if to_ms < self.dwell_until_ms:
                    break
                cursor = self.dwell_until_ms
                self.dwell_until_ms = None
                self.dwell_status = STATUS_UNDERWAY
                continue
            step_ms = min(to_ms - cursor, STEP_MS)
            speed = self.speed_ms()
            if speed <= 0.0:
                break
            travel = speed * step_ms / 1000.0
            remaining = self._remaining_m()
            if travel < remaining:
                self.s += self.direction * travel
                cursor += step_ms
            else:
                cursor += min(step_ms, max(1, round(remaining / speed * 1000.0)))
                self._arrive(cursor)
        self.last_ms = to_ms

    def _arrive(self, now_ms: int) -> None:
        if self.direction > 0:
            self.s = self.route.length_m
            dwell, status = self.dwell_at_end_ms, self.end_status
        else:
            self.s = 0.0
            dwell, status = self.dwell_at_start_ms, self.start_status
        self.direction = -self.direction
        if dwell > 0:
            self.dwell_until_ms = now_ms + dwell
            self.dwell_status = status

    def fix(self) -> tuple[float, float, float, float, int]:
        """(lat, lon, cog, sog_kn, nav_status) for the current instant, without noise."""
        lat, lon, bearing, _ = self.route.locate(self.s)
        if self.stationary:
            return lat, lon, self.last_cog, 0.0, self.dwell_status
        self.last_cog = bearing if self.direction > 0 else (bearing + 180.0) % 360.0
        if self.lane_offset_m:
            # Fade the offset out near both ends of the route, so berths and anchorages stay put.
            fade = min(1.0, self.s / LANE_FADE_M, (self.route.length_m - self.s) / LANE_FADE_M)
            if fade > 0:
                lat, lon = destination(
                    lat, lon, (self.last_cog + 90.0) % 360.0, self.lane_offset_m * fade
                )
        return lat, lon, self.last_cog, self.speed_ms() / KNOT_MS, STATUS_UNDERWAY

    def report_interval_ms(self) -> int:
        if self.stationary:
            return STATIONARY_INTERVAL_MS
        if self.speed_ms() / KNOT_MS > FAST_THRESHOLD_KN:
            return FAST_INTERVAL_MS
        return MOVING_INTERVAL_MS

    def is_silent(self, t_ms: int) -> bool:
        if self.silent_window_ms is None:
            return False
        begin, end = self.silent_window_ms
        return begin <= t_ms < end


def _vessel_rng(seed: int, idx: int) -> random.Random:
    # str seeds are hashed with sha512 by `random`: stable across runs and platforms,
    # unlike hash(), which is salted per process.
    return random.Random(f"harbor-vts:{seed}:{idx}")


def _callsign(rng: random.Random) -> str:
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return "".join(rng.choice(letters) for _ in range(4)) + str(rng.randrange(10))


class Simulator:
    """Generates AIS messages for `vessels` ships, starting at the virtual instant `start`."""

    def __init__(self, *, seed: int, vessels: int, start: datetime) -> None:
        if vessels < SCENARIO_COUNT:
            raise ValueError(f"at least {SCENARIO_COUNT} vessels are needed (forced scenarios)")
        if start.tzinfo is None:
            raise ValueError("start must be timezone-aware")
        self.seed = seed
        self.start = start.astimezone(UTC)
        self._vessels: list[_Vessel] = [
            *self._scenario_vessels(seed),
            *(self._regular_vessel(seed, i) for i in range(SCENARIO_COUNT, vessels)),
        ]
        self._heap: list[tuple[int, int, int, int]] = []  # (time_ms, seq, vessel_idx, kind)
        self._seq = 0
        self._now_ms = 0
        for vessel in self._vessels:
            first_position = vessel.rng.randrange(0, MOVING_INTERVAL_MS)
            first_static = vessel.rng.randrange(0, STATIC_FIRST_MS)
            self._push(first_position, vessel.idx, 0)
            self._push(first_static, vessel.idx, 1)

    # -- public API ---------------------------------------------------------------------
    @property
    def vessel_count(self) -> int:
        return len(self._vessels)

    @property
    def now(self) -> datetime:
        return self._at(self._now_ms)

    def advance_to(self, until: datetime) -> list[AisMessage]:
        """Return every message due up to (and including) the virtual instant `until`."""
        until_ms = int((until.astimezone(UTC) - self.start) / timedelta(milliseconds=1))
        messages: list[AisMessage] = []
        while self._heap and self._heap[0][0] <= until_ms:
            time_ms, _, idx, kind = heapq.heappop(self._heap)
            vessel = self._vessels[idx]
            if kind == 0:
                vessel.advance(time_ms)
                if not vessel.is_silent(time_ms):
                    messages.append(self._position_message(vessel, time_ms))
                self._push(time_ms + vessel.report_interval_ms(), idx, 0)
            else:
                messages.append(self._static_message(vessel, time_ms))
                self._push(time_ms + STATIC_INTERVAL_MS, idx, 1)
        self._now_ms = max(self._now_ms, until_ms)
        return messages

    # -- scheduling ---------------------------------------------------------------------
    def _push(self, time_ms: int, idx: int, kind: int) -> None:
        heapq.heappush(self._heap, (time_ms, self._seq, idx, kind))
        self._seq += 1

    def _at(self, time_ms: int) -> datetime:
        return self.start + timedelta(milliseconds=time_ms)

    # -- message building ---------------------------------------------------------------
    def _position_message(self, v: _Vessel, t_ms: int) -> AisMessage:
        lat, lon, cog, sog, status = v.fix()
        moving = not v.stationary
        rng = v.rng
        # The same five draws every time, whatever the vessel is doing.
        north, east = rng.gauss(0, GPS_SIGMA_M), rng.gauss(0, GPS_SIGMA_M)
        sog_noise, cog_noise, heading_noise = (
            rng.gauss(0, 0.1),
            rng.gauss(0, 1.5),
            rng.gauss(0, 2.0),
        )

        lat_r = round(lat + north / METERS_PER_DEG_LAT, 6)
        lon_r = round(lon + east / (METERS_PER_DEG_LAT * math.cos(math.radians(lat))), 6)
        sog_r = round(max(0.0, sog + sog_noise), 1) if moving else round(abs(sog_noise) / 2, 1)
        cog_r = round((cog + (cog_noise if moving else 0.0)) % 360.0, 1)
        if cog_r >= 360.0:  # 359.96 rounds up, and AIS reserves 360 for "not available"
            cog_r = 0.0
        heading = int(round(cog + (heading_noise if moving else 0.0))) % 360

        when = self._at(t_ms)
        raw = {
            "MessageType": "PositionReport",
            "MetaData": {
                "MMSI": v.mmsi,
                "MMSI_String": v.mmsi,
                "ShipName": v.name,
                "latitude": lat_r,
                "longitude": lon_r,
                "time_utc": _time_utc(when),
            },
            "Message": {
                "PositionReport": {
                    "Cog": cog_r,
                    "CommunicationState": 0,
                    "Latitude": lat_r,
                    "Longitude": lon_r,
                    "MessageID": 1,
                    "NavigationalStatus": status,
                    "PositionAccuracy": True,
                    "Raim": False,
                    "RateOfTurn": 0,
                    "RepeatIndicator": 0,
                    "Sog": sog_r,
                    "Spare": 0,
                    "SpecialManoeuvreIndicator": 0,
                    "Timestamp": when.second,
                    "TrueHeading": heading,
                    "UserID": v.mmsi,
                    "Valid": True,
                }
            },
        }
        return AisMessage(v.mmsi, when, "PositionReport", raw, lat_r, lon_r)

    def _static_message(self, v: _Vessel, t_ms: int) -> AisMessage:
        when = self._at(t_ms)
        bow = round(v.length_m * 0.6)
        port = v.beam_m // 2
        raw = {
            "MessageType": "ShipStaticData",
            "MetaData": {
                "MMSI": v.mmsi,
                "MMSI_String": v.mmsi,
                "ShipName": v.name,
                "time_utc": _time_utc(when),
            },
            "Message": {
                "ShipStaticData": {
                    "AisVersion": 2,
                    "CallSign": v.callsign,
                    "Destination": v.destination,
                    "Dimension": {
                        "A": bow,
                        "B": v.length_m - bow,
                        "C": port,
                        "D": v.beam_m - port,
                    },
                    "Dte": False,
                    "Eta": {
                        "Day": v.eta.day,
                        "Hour": v.eta.hour,
                        "Minute": v.eta.minute,
                        "Month": v.eta.month,
                    },
                    "FixType": 1,
                    "ImoNumber": v.imo,
                    "MaximumStaticDraught": v.draught_m,
                    "MessageID": 5,
                    "Name": v.name,
                    "RepeatIndicator": 0,
                    "Spare": False,
                    "Type": v.ship_type,
                    "UserID": v.mmsi,
                    "Valid": True,
                }
            },
        }
        return AisMessage(v.mmsi, when, "ShipStaticData", raw, None, None)

    # -- fleet construction -------------------------------------------------------------
    def _eta(self, rng: random.Random) -> datetime:
        return self.start + timedelta(hours=rng.uniform(2, 48))

    def _scenario_vessels(self, seed: int) -> list[_Vessel]:
        """Four forced scenarios the alert engine and the E2E tests rely on."""
        meet = (-24.075, -46.340)  # open bay, south of the anchorages
        leg = 3 * NM_M

        def straight(start: tuple[float, float], end: tuple[float, float], kn: float) -> Route:
            return Route.build([start, end], [kn])

        def make(idx: int, name: str, ship_type: int, route: Route, **extra: Any) -> _Vessel:
            rng = _vessel_rng(seed, idx)
            return _Vessel(
                idx=idx,
                rng=rng,
                mmsi=710_999_001 + idx,
                name=name,
                ship_type=ship_type,
                length_m=200,
                beam_m=32,
                draught_m=9.0,
                imo=9_100_000 + idx,
                callsign=_callsign(rng),
                destination="BRSSZ",
                eta=self._eta(rng),
                route=route,
                ramp=False,
                **extra,
            )

        # A heads east, B heads north, aiming 0.1 NM apart at the crossing point, both 3 NM
        # away at 12 kn: CPA ~0.1 NM, TCPA 15 min after the start (a "high" collision risk).
        a_start, a_end = destination(*meet, 270.0, leg), destination(*meet, 90.0, leg)
        cross_b = destination(*meet, 90.0, 0.1 * NM_M)
        b_start, b_end = destination(*cross_b, 180.0, leg), destination(*cross_b, 0.0, leg)

        channel = [santos.ENTRANCE, santos.BAY_TURN, santos.MOUTH, *santos.CHANNEL[:4]]
        return [
            make(0, "SIM-COLLISION-A", SHIP_TYPE_CARGO, straight(a_start, a_end, 12.0)),
            make(1, "SIM-COLLISION-B", SHIP_TYPE_CARGO, straight(b_start, b_end, 12.0)),
            # Constantly at 18 kn inside the access channel.
            make(
                2, "SIM-SPEEDER", SHIP_TYPE_CARGO, Route.build(channel, [18.0] * (len(channel) - 1))
            ),
            # Sails at 10 kn along the coast and goes silent from minute 5 to minute 20.
            make(
                3,
                "SIM-LOSTSIGNAL",
                SHIP_TYPE_TANKER,
                straight(
                    (-24.075, santos.COASTAL_WEST_LON), (-24.075, santos.COASTAL_EAST_LON), 10.0
                ),
                silent_window_ms=(300_000, 1_200_000),
            ),
        ]

    def _regular_vessel(self, seed: int, idx: int) -> _Vessel:
        rng = _vessel_rng(seed, idx)
        kind = rng.random()
        mid = rng.choice([710, 710, 710, 636, 538, 477, 255, 353, 563])

        if kind < 0.25:
            profile = "anchored"
        elif kind < 0.55:
            profile = "anchorage_to_berth"
        elif kind < 0.75:
            profile = "sea_to_berth"
        else:
            profile = "coastal"

        type_roll = rng.random()
        if profile == "coastal" and type_roll < 0.15:
            ship_type, length = SHIP_TYPE_PASSENGER, rng.randint(180, 300)
        elif type_roll < 0.65:
            ship_type, length = SHIP_TYPE_CARGO, rng.randint(150, 300)
        else:
            ship_type, length = SHIP_TYPE_TANKER, rng.randint(150, 250)
        beam = max(20, round(length * 0.16))

        common: dict[str, Any] = {
            "idx": idx,
            "rng": rng,
            "mmsi": mid * 1_000_000 + idx + 1,
            "name": f"SIM-{idx:04d}",
            "ship_type": ship_type,
            "length_m": length,
            "beam_m": beam,
            "draught_m": round(length * 0.045, 1),
            "imo": 9_100_000 + idx,
            "callsign": _callsign(rng),
            "destination": rng.choice(["BRSSZ", "BRSSZ", "BRSSZ", "BRPNG", "BRRIO"]),
            "eta": self._eta(rng),
            "speed_factor": rng.uniform(0.85, 1.1),
        }

        if profile == "anchored":
            spot = destination(
                *rng.choice(santos.ANCHORAGES), rng.uniform(0, 360), rng.uniform(0, 800)
            )
            route = Route.build([spot, destination(*spot, 0.0, 50.0)], [0.1])
            vessel = _Vessel(route=route, dwell_at_start_ms=FOREVER_MS, **common)
            vessel.dwell_until_ms = FOREVER_MS
            vessel.dwell_status = STATUS_ANCHORED
            return vessel

        if profile == "coastal":
            # A coastal lane with traffic separation: every ship keeps to the starboard side of
            # the centre line, so eastbound and westbound ships (they turn back at the ends of
            # the route) always use different sides, at least ~0.6 NM apart.
            route = santos.route_coastal(santos.COASTAL_LAT + rng.uniform(-0.0005, 0.0005))
            vessel = _Vessel(route=route, **common)
            vessel.s = rng.uniform(0, route.length_m)
            vessel.direction = rng.choice([1, -1])
            vessel.lane_offset_m = rng.uniform(550.0, 1100.0)
            vessel.refresh_cog()
            return vessel

        channel_index = rng.randrange(len(santos.CHANNEL))
        berth_dwell = rng.randint(2 * 3600, 10 * 3600) * 1000
        if profile == "anchorage_to_berth":
            spot = destination(
                *rng.choice(santos.ANCHORAGES), rng.uniform(0, 360), rng.uniform(0, 600)
            )
            route = santos.route_anchorage_to_berth(spot, channel_index)
            anchor_dwell = rng.randint(20 * 60, 90 * 60) * 1000
        else:
            route = santos.route_sea_to_berth(channel_index)
            anchor_dwell = 0

        vessel = _Vessel(
            route=route,
            dwell_at_start_ms=anchor_dwell,
            dwell_at_end_ms=berth_dwell,
            **common,
        )
        phase = rng.random()
        if phase < 0.30:  # already alongside, leaves after a random part of its stay
            vessel.s, vessel.direction = route.length_m, -1
            vessel.dwell_until_ms = rng.randrange(1, berth_dwell)
            vessel.dwell_status = STATUS_MOORED
        elif phase < 0.45 and anchor_dwell > 0:  # waiting at the anchorage
            vessel.s, vessel.direction = 0.0, 1
            vessel.dwell_until_ms = rng.randrange(1, anchor_dwell)
            vessel.dwell_status = STATUS_ANCHORED
        else:  # somewhere along the route
            vessel.s = rng.uniform(0, route.length_m)
            vessel.direction = rng.choice([1, -1])
        vessel.lane_offset_m = rng.uniform(20.0, 80.0)  # the channel is narrow
        vessel.refresh_cog()
        return vessel


def _time_utc(when: datetime) -> str:
    return f"{when:%Y-%m-%d %H:%M:%S}.{when.microsecond:06d} +0000 UTC"
