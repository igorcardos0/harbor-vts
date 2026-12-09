"""Live fan-out of vessel positions to WebSocket clients.

The point of this module is to decouple the rate of the AIS feed from the rate of the browser:
the feed may send 10 messages per second for one vessel, the browser needs at most one frame per
second with one item per vessel. So:

1. `ingest_position` keeps ONLY the newest position of each vessel (`pending[mmsi]`).
2. Every `flush_ms` the hub swaps `pending` for an empty dict and builds ONE frame per client,
   with only the vessels inside that client's bounding box.
3. A slow client never blocks the others: each client owns a one-slot mailbox. A new frame
   overwrites the one it has not read yet, so a slow reader skips frames instead of piling them up.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from datetime import UTC, datetime
from typing import Any

from harbor_api.limits import BBox

Item = dict[str, Any]


class Client:
    def __init__(self) -> None:
        self.bbox: BBox | None = None
        self.known: set[int] = set()  # vessels whose static data this client already received
        self.event = asyncio.Event()
        self._frame: Item | None = None
        self._statics: dict[int, Item] = {}
        self.dropped = 0  # frames overwritten before the client read them
        # Alerts are rare and important: they are queued (bounded), never overwritten like frames.
        self._alerts: deque[Item] = deque(maxlen=200)

    def offer(self, frame: Item, statics: dict[int, Item]) -> None:
        if self._frame is not None:
            self.dropped += 1  # the previous frame was never read: replaced, not queued
        self._frame = frame
        # Statics are sent once per vessel, so they must survive a dropped frame.
        self._statics.update(statics)
        self.event.set()

    def offer_alert(self, alert: Item) -> None:
        self._alerts.append(alert)
        self.event.set()

    def take_alerts(self) -> list[Item]:
        alerts = list(self._alerts)
        self._alerts.clear()
        return alerts

    def take(self) -> tuple[Item | None, list[Item]]:
        frame, statics = self._frame, list(self._statics.values())
        self._frame = None
        self.known.update(self._statics)
        self._statics = {}
        self.event.clear()
        return frame, statics


class Rate:
    """Messages per second over a sliding window, kept in one-second buckets."""

    def __init__(self, window_s: int = 10) -> None:
        self._window = window_s
        self._buckets: deque[list[int]] = deque()  # [second, count]

    def add(self, n: int = 1, now: float | None = None) -> None:
        second = int(time.monotonic() if now is None else now)
        if self._buckets and self._buckets[-1][0] == second:
            self._buckets[-1][1] += n
        else:
            self._buckets.append([second, n])
        self._trim(second)

    def per_second(self, now: float | None = None) -> float:
        self._trim(int(time.monotonic() if now is None else now))
        return round(sum(c for _, c in self._buckets) / self._window, 2)

    def _trim(self, second: int) -> None:
        while self._buckets and self._buckets[0][0] <= second - self._window:
            self._buckets.popleft()


class LiveHub:
    def __init__(self) -> None:
        self._pending: dict[int, Item] = {}
        self._statics: dict[int, Item] = {}
        self._clients: set[Client] = set()
        self.rate = Rate()
        self.dropped_frames = 0  # of clients that already left; live ones are added on read

    @property
    def clients(self) -> int:
        return len(self._clients)

    def register(self, client: Client) -> None:
        self._clients.add(client)

    def unregister(self, client: Client) -> None:
        if client in self._clients:
            self.dropped_frames += client.dropped
        self._clients.discard(client)

    @property
    def dropped_total(self) -> int:
        return self.dropped_frames + sum(c.dropped for c in self._clients)

    def ingest_position(self, item: Item) -> None:
        self.rate.add()
        current = self._pending.get(item["mmsi"])
        if current is None or item["t"] >= current["t"]:  # an old message never replaces a newer
            self._pending[item["mmsi"]] = item

    def ingest_static(self, item: Item) -> None:
        self._statics[item["mmsi"]] = item

    def ingest_alert(self, alert: Item) -> None:
        """Alerts go out at once to every client, without waiting for the next flush.

        Only `opened` and `closed` are pushed. The engine republishes every open alert every 15 s
        (`updated`) to keep the topic fresh: with a thousand open alerts that is ~70 frames per
        second to each of 500 clients, for numbers the list already refreshes on its own.
        """
        if alert.get("change") == "updated":
            return
        for client in self._clients:
            client.offer_alert(alert)

    def flush(self, now: datetime | None = None) -> int:
        """Build and hand out one frame per client. Returns the number of vessels flushed."""
        batch, self._pending = self._pending, {}
        if not batch:
            return 0
        stamp = (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for client in self._clients:
            if client.bbox is None:
                continue
            west, south, east, north = client.bbox
            items = [
                i for i in batch.values() if west <= i["lon"] <= east and south <= i["lat"] <= north
            ]
            if not items:
                continue
            statics = {
                i["mmsi"]: self._statics[i["mmsi"]]
                for i in items
                if i["mmsi"] not in client.known and i["mmsi"] in self._statics
            }
            client.offer({"type": "positions", "ts": stamp, "items": items}, statics)
        return len(batch)

    async def run_flusher(self, stop: asyncio.Event, flush_ms: int) -> None:
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=flush_ms / 1000)
            except TimeoutError:
                self.flush()
