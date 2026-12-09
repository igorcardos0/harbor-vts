"""Consumes `vessel.position.v1`, runs the engine, stores and publishes the alerts.

Delivery is at-least-once: the Kafka offset is committed only after the alerts are in the database
and on `alert.v1`. After a crash the same positions are read again, the engine produces the same
alerts with the same ids, and the upserts change nothing.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections import Counter
from datetime import UTC, datetime
from typing import Any

import asyncpg
from aiokafka.errors import KafkaError

from harbor_alerts.engine import AlertEngine
from harbor_alerts.events import TOPIC_ALERT, alert_event
from harbor_alerts.model import Change, Position
from harbor_alerts.store import Store
from harbor_common.kafka import EventProducer
from harbor_common.log import get_logger
from harbor_common.metrics import register_counters, register_gauge

TOPIC_POSITION = "vessel.position.v1"
SWEEP_EVERY_S = 2.0
ZONES_EVERY_S = 30.0
BACKOFF_START_S, BACKOFF_MAX_S = 0.5, 8.0

log = get_logger(__name__)

# Dependencies being unreachable is an outage, not a bad message: wait and retry (ADR 0006).
OUTAGE = (
    OSError,
    KafkaError,
    asyncpg.PostgresConnectionError,
    asyncpg.InterfaceError,
    asyncpg.CannotConnectNowError,
)


def position_from_event(event: dict[str, Any]) -> Position | None:
    """None for an event that is not usable (the engine needs a speed and a course to reason)."""
    payload = event["payload"]
    return Position(
        mmsi=event["mmsi"],
        t=datetime.fromisoformat(event["occurred_at"]).astimezone(UTC),
        lat=payload["lat"],
        lon=payload["lon"],
        sog_kn=payload["sog_kn"],
        cog_deg=payload["cog_deg"],
        source=event["source"],
    )


class AlertService:
    def __init__(
        self,
        *,
        consumer: Any,
        store: Store,
        producer: EventProducer,
        engine: AlertEngine,
        stop: asyncio.Event,
        alert_topic: str = TOPIC_ALERT,
    ) -> None:
        self.consumer = consumer
        self.store = store
        self.producer = producer
        self.engine = engine
        self.stop = stop
        self.alert_topic = alert_topic
        self.stats: Counter[str] = Counter()
        register_counters(
            "harbor_alerts_events",
            "Positions consumed and alert changes produced, by kind.",
            lambda: self.stats,
        )
        register_gauge(
            "harbor_alerts_open",
            "Alerts currently open in the engine.",
            lambda: len(engine.open_alerts),
        )
        register_gauge(
            "harbor_alerts_tracked_vessels",
            "Vessels the engine holds state for.",
            lambda: engine.vessels,
        )

    async def run(self) -> None:
        await self._refresh_zones()
        self.engine.load_open(await self.store.load_open_alerts())
        next_sweep = next_zones = asyncio.get_running_loop().time()
        while not self.stop.is_set():
            batches = await self.consumer.getmany(timeout_ms=500, max_records=500)
            changes: list[Change] = []
            for records in batches.values():
                for record in records:
                    changes += self._handle(record.value)
            loop_time = asyncio.get_running_loop().time()
            if loop_time >= next_sweep:
                changes += self.engine.sweep()
                next_sweep = loop_time + SWEEP_EVERY_S
            if loop_time >= next_zones:
                await self._refresh_zones()
                next_zones = loop_time + ZONES_EVERY_S
            if changes or batches:
                if changes:
                    await self._deliver(changes)
                if batches:
                    await self._with_retry(self.consumer.commit)

    def _handle(self, raw: bytes) -> list[Change]:
        try:
            position = position_from_event(json.loads(raw))
        except (ValueError, KeyError, TypeError) as exc:
            self.stats["skipped"] += 1
            log.warning("position_skipped", error=repr(exc))
            return []
        if position is None:
            return []
        self.stats["positions"] += 1
        return self.engine.on_position(position)

    async def _deliver(self, changes: list[Change]) -> None:
        await self._with_retry(lambda: self.store.save(changes))
        now = datetime.now(UTC)
        for change in changes:
            await self._with_retry(lambda c=change: self._publish(c, now))
            self.stats[change.kind] += 1
            log.info(
                "alert_" + change.kind,
                type=change.alert.type,
                severity=change.alert.severity,
                mmsi=change.alert.mmsi,
                other_mmsi=change.alert.other_mmsi,
                dedup_key=change.alert.dedup_key,
            )

    async def _publish(self, change: Change, now: datetime) -> None:
        delivery = await self.producer.publish(
            self.alert_topic, alert_event(change, now), key=change.alert.dedup_key
        )
        await delivery

    async def _refresh_zones(self) -> None:
        zones = await self._with_retry(self.store.load_zones)
        self.engine.set_zones(zones)

    async def _with_retry(self, operation: Any) -> Any:
        """Retry forever on outages, with backoff; any other error is a bug and propagates."""
        delay = BACKOFF_START_S
        while True:
            try:
                return await operation()
            except OUTAGE as exc:
                log.warning("dependency_down", error=repr(exc), retry_in_s=delay)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self.stop.wait(), timeout=delay)
                if self.stop.is_set():
                    raise
                delay = min(BACKOFF_MAX_S, delay * 2)
