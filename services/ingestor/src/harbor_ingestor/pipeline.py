"""Glue between a message source and Kafka."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from datetime import datetime, timedelta
from typing import Any, Protocol

from harbor_common.envelope import Envelope, Source, build_ais_raw
from harbor_common.log import get_logger
from harbor_ingestor.messages import AisMessage
from harbor_ingestor.simulator import Simulator

TOPIC_AIS_RAW = "ais.raw.v1"

log = get_logger(__name__)


class Publisher(Protocol):
    delivered: int
    failed: int

    async def publish(self, topic: str, envelope: Envelope) -> asyncio.Future[Any]: ...


class MessageSource(Protocol):
    def messages(self) -> AsyncIterator[AisMessage]: ...


def to_envelope(message: AisMessage, source: Source = "simulator") -> Envelope:
    """Wrap an AIS message in the standard envelope (deterministic event_id)."""
    return build_ais_raw(
        source=source,
        mmsi=message.mmsi,
        occurred_at=message.occurred_at,
        msg_type=message.msg_type,
        raw=message.raw,
        lat=message.lat,
        lon=message.lon,
    )


async def pump(simulator: Simulator, publisher: Publisher, until: datetime) -> int:
    """Publish every simulated message due up to the virtual instant `until`."""
    messages = simulator.advance_to(until)
    for message in messages:
        await publisher.publish(TOPIC_AIS_RAW, to_envelope(message))
    return len(messages)


async def run_live(source: MessageSource, publisher: Publisher, origin: Source) -> None:
    """Publish every message of a live source until it ends; `origin` labels the events."""
    count = 0
    async for message in source.messages():
        await publisher.publish(TOPIC_AIS_RAW, to_envelope(message, origin))
        count += 1
        if count == 1:
            log.info("first_live_message", origin=origin, mmsi=message.mmsi)


async def run_simulator(
    simulator: Simulator,
    publisher: Publisher,
    stop: asyncio.Event,
    *,
    speed: float = 1.0,
    tick_s: float = 0.25,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Advance virtual time in step with the wall clock (times `speed`) until `stop` is set."""
    wall_start = clock()
    virtual_start = simulator.start
    log.info(
        "simulator_started",
        vessels=simulator.vessel_count,
        seed=simulator.seed,
        virtual_start=virtual_start.isoformat(),
        speed=speed,
    )
    while not stop.is_set():
        virtual_now = virtual_start + timedelta(seconds=(clock() - wall_start) * speed)
        await pump(simulator, publisher, virtual_now)
        try:
            await asyncio.wait_for(stop.wait(), timeout=tick_s)
        except TimeoutError:
            pass


async def report_stats(
    publisher: Publisher,
    stop: asyncio.Event,
    *,
    interval_s: float = 10.0,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Log throughput periodically."""
    last_time, last_delivered = clock(), publisher.delivered
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_s)
        except TimeoutError:
            pass
        now = clock()
        rate = (publisher.delivered - last_delivered) / max(now - last_time, 1e-9)
        log.info(
            "ingest_stats",
            delivered=publisher.delivered,
            failed=publisher.failed,
            msgs_per_s=round(rate, 1),
        )
        last_time, last_delivered = now, publisher.delivered
