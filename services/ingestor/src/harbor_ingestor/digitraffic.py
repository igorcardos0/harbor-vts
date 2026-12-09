"""Digitraffic (Fintraffic, Finland) live AIS over MQTT-over-WebSocket.

Digitraffic is open data and the only free *push* AIS stream found after AISStream.io
announced its shutdown (see docs/adr/0004-fonte-ais.md). It covers Finnish waters only.

What was checked against the live feed (2026-12-09) and shapes this module:

* `wss://meri.digitraffic.fi:443/mqtt`, topics `vessels-v2/<mmsi>/location` and
  `vessels-v2/<mmsi>/metadata`. Roughly 40 location and 3 metadata messages per second for
  the whole Baltic, so the area filter has to be applied here (MQTT can only filter by vessel).
* The MMSI is in the topic, not in the body.
* Location `time` is epoch seconds; metadata `timestamp` is epoch milliseconds.
* `sog` 102.3 does occur: AIS "not available" values pass through unchanged, exactly like in
  the AISStream feed, and are left for the processor to handle.
* Metadata `draught` is in 1/10 m and `eta` is the AIS bit-packed ETA
  (month 4 bits, day 5, hour 5, minute 6).

Both message kinds are converted to the AISStream JSON layout, so everything downstream is
source-agnostic.
"""

from __future__ import annotations

import asyncio
import json
import random
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime
from typing import Any

import aiomqtt

from harbor_common.log import get_logger
from harbor_common.settings import BBox
from harbor_ingestor.aisstream import backoff_delay
from harbor_ingestor.messages import AisMessage

HOST = "meri.digitraffic.fi"
PORT = 443
PATH = "/mqtt"
TOPICS = ("vessels-v2/+/location", "vessels-v2/+/metadata", "vessels-v2/status")

log = get_logger(__name__)


# -- mapping to the AISStream layout ----------------------------------------------------


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _time_utc(when: datetime) -> str:
    return f"{when:%Y-%m-%d %H:%M:%S}.{when.microsecond:06d} +0000 UTC"


def decode_eta(packed: object) -> dict[str, int]:
    """AIS bit-packed ETA -> {Month, Day, Hour, Minute}.

    "Not available" is month 0, day 0, hour 24, minute 60 and is kept as is.
    """
    value = _int(packed) or 0
    return {
        "Month": (value >> 16) & 0xF,
        "Day": (value >> 11) & 0x1F,
        "Hour": (value >> 6) & 0x1F,
        "Minute": value & 0x3F,
    }


def parse_location(mmsi: int, body: dict[str, Any]) -> AisMessage | None:
    lat, lon = _number(body.get("lat")), _number(body.get("lon"))
    seconds = _number(body.get("time"))
    if lat is None or lon is None or seconds is None:
        return None
    when = datetime.fromtimestamp(seconds, UTC)
    raw = {
        "MessageType": "PositionReport",
        "MetaData": {"MMSI": mmsi, "time_utc": _time_utc(when)},
        "Message": {
            "PositionReport": {
                "Cog": body.get("cog"),
                "Latitude": lat,
                "Longitude": lon,
                "MessageID": 1,
                "NavigationalStatus": body.get("navStat"),
                "PositionAccuracy": body.get("posAcc"),
                "Raim": body.get("raim"),
                "RateOfTurn": body.get("rot"),
                "Sog": body.get("sog"),
                "Timestamp": when.second,
                "TrueHeading": body.get("heading"),
                "UserID": mmsi,
                "Valid": True,
            }
        },
    }
    return AisMessage(mmsi, when, "PositionReport", raw, lat, lon)


def parse_metadata(mmsi: int, body: dict[str, Any]) -> AisMessage | None:
    millis = _number(body.get("timestamp"))
    if millis is None:
        return None
    when = datetime.fromtimestamp(millis / 1000.0, UTC)
    draught = _number(body.get("draught"))
    name = body.get("name")
    raw = {
        "MessageType": "ShipStaticData",
        "MetaData": {
            "MMSI": mmsi,
            "ShipName": name.strip() if isinstance(name, str) else name,
            "time_utc": _time_utc(when),
        },
        "Message": {
            "ShipStaticData": {
                "CallSign": body.get("callSign"),
                "Destination": body.get("destination"),
                "Dimension": {
                    "A": body.get("refA"),
                    "B": body.get("refB"),
                    "C": body.get("refC"),
                    "D": body.get("refD"),
                },
                "Eta": decode_eta(body.get("eta")),
                "FixType": body.get("posType"),
                "ImoNumber": body.get("imo"),
                "MaximumStaticDraught": None if draught is None else draught / 10.0,
                "MessageID": 5,
                "Name": name.strip() if isinstance(name, str) else name,
                "Type": body.get("type"),
                "UserID": mmsi,
                "Valid": True,
            }
        },
    }
    return AisMessage(mmsi, when, "ShipStaticData", raw, None, None)


def in_bbox(lat: float, lon: float, bbox: BBox) -> bool:
    south, west, north, east = bbox
    return south <= lat <= north and west <= lon <= east


# -- client ------------------------------------------------------------------------------


def _default_connect() -> AbstractAsyncContextManager[Any]:
    return aiomqtt.Client(
        HOST,
        port=PORT,
        transport="websockets",
        websocket_path=PATH,
        tls_params=aiomqtt.TLSParameters(),
        # Digitraffic asks clients to identify the app; a random suffix avoids two
        # instances kicking each other off with the same client id.
        identifier=f"harbor-vts-{uuid.uuid4().hex[:8]}",
        keepalive=30,
        timeout=20,
    )


class DigitrafficClient:
    """Yields AisMessages for vessels inside `bbox`, reconnecting forever until `stop` is set."""

    def __init__(
        self,
        *,
        bbox: BBox,
        stop: asyncio.Event,
        connect: Callable[[], AbstractAsyncContextManager[Any]] = _default_connect,
        # Digitraffic limits MQTT connections per IP, so back off more gently than usual.
        backoff_base: float = 5.0,
        backoff_cap: float = 120.0,
        silence_timeout: float = 120.0,
        rng: random.Random | None = None,
        sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
    ) -> None:
        self._bbox = bbox
        self._stop = stop
        self._connect = connect
        self._backoff_base = backoff_base
        self._backoff_cap = backoff_cap
        self._silence_timeout = silence_timeout
        self._rng = rng or random.Random()
        self._sleep = sleep
        self._in_area: set[int] = set()
        self.connections = 0
        self.outside_area = 0
        self.bad_messages = 0

    async def messages(self) -> AsyncIterator[AisMessage]:
        attempt = 0
        while not self._stop.is_set():
            received_any = False
            try:
                async with self._connect() as client:
                    self.connections += 1
                    log.info("digitraffic_connected", connection=self.connections)
                    for topic in TOPICS:
                        await client.subscribe(topic)
                    async for message in self._read(client):
                        received_any = True
                        yield message
            except (aiomqtt.MqttError, OSError, TimeoutError) as exc:
                log.warning("digitraffic_disconnected", error=repr(exc))

            if self._stop.is_set():
                break
            attempt = 0 if received_any else attempt + 1
            delay = backoff_delay(
                max(attempt - 1, 0), base=self._backoff_base, cap=self._backoff_cap, rng=self._rng
            )
            log.info("digitraffic_reconnecting", in_seconds=round(delay, 2), attempt=attempt)
            await self._sleep_or_stop(delay)

    async def _read(self, client: Any) -> AsyncIterator[AisMessage]:
        """Read MQTT messages until stop; raise TimeoutError if the feed goes silent."""
        incoming = client.messages.__aiter__()
        stopper = asyncio.ensure_future(self._stop.wait())
        try:
            while True:
                pending = asyncio.ensure_future(incoming.__anext__())
                done, _ = await asyncio.wait(
                    {pending, stopper},
                    timeout=self._silence_timeout,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if not done:
                    pending.cancel()
                    raise TimeoutError(f"no MQTT message for {self._silence_timeout:.0f} s")
                if pending not in done:  # stop was requested
                    pending.cancel()
                    return
                try:
                    mqtt_message = pending.result()
                except StopAsyncIteration:
                    return
                converted = self._convert(mqtt_message)
                if converted is not None:
                    yield converted
        finally:
            stopper.cancel()

    def _convert(self, mqtt_message: Any) -> AisMessage | None:
        parts = str(mqtt_message.topic).split("/")
        if len(parts) != 3 or parts[0] != "vessels-v2" or parts[2] not in ("location", "metadata"):
            return None  # e.g. the status topic
        try:
            mmsi = int(parts[1])
            body = json.loads(mqtt_message.payload)
        except (ValueError, UnicodeDecodeError):
            self.bad_messages += 1
            return None
        if not isinstance(body, dict) or not 1 <= mmsi <= 999_999_999:
            self.bad_messages += 1
            return None

        if parts[2] == "location":
            message = parse_location(mmsi, body)
            if message is None:
                self.bad_messages += 1
                return None
            assert message.lat is not None and message.lon is not None
            if not in_bbox(message.lat, message.lon, self._bbox):
                self.outside_area += 1
                return None
            self._in_area.add(mmsi)
            return message

        # Metadata has no position: forward it only for vessels already seen in the area.
        if mmsi not in self._in_area:
            return None
        message = parse_metadata(mmsi, body)
        if message is None:
            self.bad_messages += 1
        return message

    async def _sleep_or_stop(self, delay: float) -> None:
        sleeper = asyncio.ensure_future(self._sleep(delay))
        stopper = asyncio.ensure_future(self._stop.wait())
        try:
            await asyncio.wait({sleeper, stopper}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            sleeper.cancel()
            stopper.cancel()
