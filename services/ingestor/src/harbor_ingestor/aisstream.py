"""AISStream.io WebSocket client.

AISStream is a free aggregator of live AIS. Facts taken from its documentation (checked
2026-12-09), which shape this code:

* The first message after connecting must be a subscription, sent within 3 s, or the server
  closes the connection.
* Frames arrive as BINARY WebSocket frames holding UTF-8 JSON.
* The server drops clients that do not read fast enough, so the read loop must stay light.
* Disconnects are routine: reconnect with exponential backoff plus jitter.
* The documentation announces the service will be shut down on 2026-12-31. This module stays
  useful as a live-source adapter, but the simulator is the default source for that reason
  (see docs/adr/0004-fonte-ais.md).

Not documented by AISStream, hence handled defensively: the shape of `MetaData` (we only use
`time_utc`, with a fallback), the text of error frames and the "not available" sentinels.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import SecretStr
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidHandshake, WebSocketException

from harbor_common.log import get_logger
from harbor_common.settings import BBox
from harbor_ingestor.messages import AisMessage, MsgType

DEFAULT_URL = "wss://stream.aisstream.io/v0/stream"
WANTED_TYPES: tuple[MsgType, ...] = ("PositionReport", "ShipStaticData")

log = get_logger(__name__)

_TIME_UTC = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?")


class AisStreamError(Exception):
    """The server sent an error frame."""


# -- parsing -----------------------------------------------------------------------------


def parse_time_utc(value: object) -> datetime | None:
    """Parse AISStream's `time_utc` (e.g. '2026-12-09 11:32:10.123456 +0000 UTC')."""
    if not isinstance(value, str):
        return None
    match = _TIME_UTC.match(value)
    if match is None:
        return None
    day, clock, fraction = match.groups()
    micros = int((fraction or "0").ljust(6, "0")[:6])
    try:
        parsed = datetime.fromisoformat(f"{day}T{clock}")
    except ValueError:
        return None
    return parsed.replace(microsecond=micros, tzinfo=UTC)


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def parse_message(
    frame: dict[str, Any], *, now: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> AisMessage | None:
    """Turn one AISStream frame into an AisMessage, or None if we do not use it.

    The position comes from `Message.PositionReport` (documented). `MetaData` is only read
    for the timestamp; if it is missing or malformed the arrival time is used, which loses
    the "same message => same event_id" property for that message.
    """
    msg_type = frame.get("MessageType")
    if msg_type not in WANTED_TYPES:
        return None
    body = frame.get("Message")
    payload = body.get(msg_type) if isinstance(body, dict) else None
    if not isinstance(payload, dict):
        return None

    mmsi = payload.get("UserID")
    if not isinstance(mmsi, int) or isinstance(mmsi, bool):
        meta = frame.get("MetaData")
        mmsi = meta.get("MMSI") if isinstance(meta, dict) else None
    if not isinstance(mmsi, int) or isinstance(mmsi, bool) or not 1 <= mmsi <= 999_999_999:
        return None

    meta = frame.get("MetaData")
    occurred_at = parse_time_utc(meta.get("time_utc") if isinstance(meta, dict) else None)

    lat = lon = None
    if msg_type == "PositionReport":
        lat, lon = _number(payload.get("Latitude")), _number(payload.get("Longitude"))
        if lat is None or lon is None:
            return None

    return AisMessage(
        mmsi=mmsi,
        occurred_at=occurred_at or now(),
        msg_type=msg_type,
        raw=frame,
        lat=lat,
        lon=lon,
    )


def subscription(api_key: str, bbox: BBox) -> dict[str, Any]:
    """The subscription message. `bbox` is (south, west, north, east)."""
    south, west, north, east = bbox
    return {
        "APIKey": api_key,
        # Same corner order as the documentation example: [lat, lon] pairs, northern first.
        "BoundingBoxes": [[[north, west], [south, east]]],
        "FilterMessageTypes": list(WANTED_TYPES),
    }


def backoff_delay(attempt: int, *, base: float, cap: float, rng: random.Random) -> float:
    """Exponential backoff with "equal jitter": half fixed, half random.

    attempt 0 -> ~base, 1 -> ~2*base, 2 -> ~4*base ... never above `cap`. The random half
    keeps many clients from reconnecting in lockstep after an outage.
    """
    # The exponent is clamped: after ~17 h of outage `2.0**attempt` would overflow a float
    # and crash a client that is supposed to keep retrying.
    ceiling = min(cap, base * (2.0 ** min(attempt, 60)))
    return ceiling / 2 + rng.uniform(0, ceiling / 2)


# -- client ------------------------------------------------------------------------------


class AisStreamClient:
    def __init__(
        self,
        *,
        api_key: SecretStr,
        bbox: BBox,
        stop: asyncio.Event,
        url: str = DEFAULT_URL,
        backoff_base: float = 1.0,
        backoff_cap: float = 60.0,
        open_timeout: float = 60.0,
        rng: random.Random | None = None,
        sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
    ) -> None:
        self._api_key = api_key
        self._bbox = bbox
        self._stop = stop
        self._url = url
        self._backoff_base = backoff_base
        self._backoff_cap = backoff_cap
        self._open_timeout = open_timeout
        self._rng = rng or random.Random()
        self._sleep = sleep
        self.connections = 0
        self.bad_frames = 0
        self.ignored = 0

    async def messages(self) -> AsyncIterator[AisMessage]:
        """Yield messages forever, reconnecting as needed, until `stop` is set."""
        attempt = 0
        while not self._stop.is_set():
            received_any = False
            try:
                opened = await self._open()
                if opened is None:  # stop was requested while still connecting
                    break
                async with opened as ws:
                    self.connections += 1
                    log.info("aisstream_connected", url=self._url, connection=self.connections)
                    closer = asyncio.create_task(self._close_on_stop(ws))
                    try:
                        await ws.send(
                            json.dumps(subscription(self._api_key.get_secret_value(), self._bbox))
                        )
                        async for frame in ws:
                            message = self._handle_frame(frame)
                            if message is not None:
                                received_any = True
                                yield message
                    finally:
                        closer.cancel()
            except AisStreamError as exc:
                log.error("aisstream_error_frame", error=str(exc))
            except (WebSocketException, InvalidHandshake, OSError, TimeoutError) as exc:
                log.warning("aisstream_disconnected", error=repr(exc))

            if self._stop.is_set():
                break
            # A connection that delivered data was healthy: start the backoff over.
            attempt = 0 if received_any else attempt + 1
            delay = backoff_delay(
                max(attempt - 1, 0), base=self._backoff_base, cap=self._backoff_cap, rng=self._rng
            )
            log.info("aisstream_reconnecting", in_seconds=round(delay, 2), attempt=attempt)
            await self._sleep_or_stop(delay)

    async def _open(self) -> ClientConnection | None:
        """Open the connection, giving up early if `stop` is set during the handshake.

        The real service has been seen taking ~30 s to answer the handshake, so the timeout is
        generous, and the wait must not block a shutdown.
        """
        opener = asyncio.ensure_future(connect(self._url, open_timeout=self._open_timeout))
        stopper = asyncio.ensure_future(self._stop.wait())
        try:
            await asyncio.wait({opener, stopper}, return_when=asyncio.FIRST_COMPLETED)
            if not opener.done():
                opener.cancel()
                return None
            return opener.result()
        finally:
            stopper.cancel()

    async def _close_on_stop(self, ws: ClientConnection) -> None:
        await self._stop.wait()
        await ws.close()

    async def _sleep_or_stop(self, delay: float) -> None:
        sleeper = asyncio.ensure_future(self._sleep(delay))
        stopper = asyncio.ensure_future(self._stop.wait())
        try:
            await asyncio.wait({sleeper, stopper}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            sleeper.cancel()
            stopper.cancel()

    def _handle_frame(self, frame: str | bytes) -> AisMessage | None:
        try:
            data = json.loads(frame)  # json.loads accepts bytes (UTF-8)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.bad_frames += 1
            log.warning("aisstream_bad_frame", size=len(frame))
            return None
        if not isinstance(data, dict):
            self.bad_frames += 1
            return None
        if "error" in data:
            raise AisStreamError(str(data["error"]))
        if data.get("MessageType") == "SubscriptionConfirmation":
            log.info("aisstream_subscribed")
            return None
        message = parse_message(data)
        if message is None:
            self.ignored += 1
        return message
