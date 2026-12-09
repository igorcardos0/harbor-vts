"""Reads the derived topics and feeds the live hub."""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from datetime import datetime
from typing import Any

from aiokafka import AIOKafkaConsumer

from harbor_api.live import Item, LiveHub
from harbor_common.log import get_logger

TOPIC_POSITION = "vessel.position.v1"
TOPIC_STATIC = "vessel.static.v1"
TOPIC_ALERT = "alert.v1"

log = get_logger(__name__)


def position_item(event: dict[str, Any]) -> Item:
    payload = event["payload"]
    return {
        "mmsi": event["mmsi"],
        "lat": payload["lat"],
        "lon": payload["lon"],
        "sog": payload["sog_kn"],
        "cog": payload["cog_deg"],
        "hdg": payload["heading_deg"],
        "st": payload["nav_status"],
        "t": int(datetime.fromisoformat(event["occurred_at"]).timestamp()),
    }


def alert_item(event: dict[str, Any]) -> Item:
    """What the browser needs to show a toast and to refresh its list."""
    p = event["payload"]
    return {
        "id": p["alert_id"],
        "type": p["type"],
        "severity": p["severity"],
        "change": p["change"],
        "mmsi": p["mmsi"],
        "other_mmsi": p["other_mmsi"],
        "zone_id": p["zone_id"],
        "data": p["data"],
        "updated_at": p["updated_at"],
    }


def static_item(event: dict[str, Any]) -> Item:
    payload = event["payload"]
    return {
        "mmsi": event["mmsi"],
        "name": payload["name"],
        "grp": payload["ship_type_group"],
        "len": payload["length_m"],
    }


async def consume(consumer: Any, hub: LiveHub, topic: str) -> None:
    """Feed the hub until cancelled. A malformed message is skipped, never fatal."""
    handlers = {
        TOPIC_POSITION: (position_item, hub.ingest_position),
        TOPIC_STATIC: (static_item, hub.ingest_static),
        TOPIC_ALERT: (alert_item, hub.ingest_alert),
    }
    convert, ingest = handlers[topic]
    async for message in consumer:
        try:
            ingest(convert(json.loads(message.value)))
        except (ValueError, KeyError, TypeError) as exc:
            log.warning("feed_message_skipped", topic=topic, error=repr(exc))


def make_consumer(bootstrap: str, topic: str, *, from_start: bool) -> AIOKafkaConsumer:
    """Each API instance needs EVERY message, so each gets a group of its own. Nothing is
    committed: the live view only cares about now (positions) or the latest value (statics)."""
    return AIOKafkaConsumer(
        topic,
        bootstrap_servers=bootstrap,
        group_id=f"api-{uuid.uuid4().hex[:8]}",
        enable_auto_commit=False,
        # Static data lives in a compacted topic: read all of it to know every vessel's name.
        auto_offset_reset="earliest" if from_start else "latest",
    )


async def run_feed(bootstrap: str, hub: LiveHub, stop: asyncio.Event) -> None:
    consumers = [
        (make_consumer(bootstrap, TOPIC_POSITION, from_start=False), TOPIC_POSITION),
        (make_consumer(bootstrap, TOPIC_STATIC, from_start=True), TOPIC_STATIC),
        # Only alerts from now on: the list of past alerts comes from the REST API.
        (make_consumer(bootstrap, TOPIC_ALERT, from_start=False), TOPIC_ALERT),
    ]
    tasks: list[asyncio.Task[None]] = []
    try:
        for consumer, topic in consumers:
            await consumer.start()
            tasks.append(asyncio.create_task(consume(consumer, hub, topic)))
        log.info("live_feed_started", bootstrap=bootstrap)
        await stop.wait()
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        for consumer, _ in consumers:
            with contextlib.suppress(Exception):
                await consumer.stop()


async def run_feed_forever(bootstrap: str, hub: LiveHub, stop: asyncio.Event) -> None:
    """Keep the live feed alive: if Kafka is down at start or drops later, retry instead of
    dying. The REST API keeps working in the meantime (it only needs the database)."""
    while not stop.is_set():
        try:
            await run_feed(bootstrap, hub, stop)
        except Exception as exc:
            log.error("live_feed_failed", error=repr(exc), retry_in_s=5)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=5)
