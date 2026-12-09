"""The processing loop: consume `ais.raw.v1`, write to PostgreSQL, publish derived events.

Delivery guarantee: **at least once, made effectively exactly-once by idempotent writes**.
The offset is committed only after (1) the database write, (2) the derived events were
acknowledged by Kafka and (3) failed messages reached the DLQ. A crash anywhere before the commit
means the batch is delivered again, and the idempotent SQL makes the repeat harmless.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from prometheus_client import Histogram

from harbor_common.contracts import validate_event
from harbor_common.envelope import Envelope
from harbor_common.log import get_logger
from harbor_common.metrics import register_counters
from harbor_processor.errors import is_permanent_db_error, is_transient
from harbor_processor.events import TOPIC_POSITION, TOPIC_STATIC, position_event, static_event
from harbor_processor.normalize import (
    InvalidMessage,
    PositionRecord,
    StaticRecord,
    normalize_position,
    normalize_static,
)
from harbor_processor.retry import Interrupted, Retrier

TOPIC_RAW = "ais.raw.v1"
TOPIC_DLQ = "ais.raw.v1.dlq"


@dataclass(frozen=True, slots=True)
class Topics:
    """Topic names. The defaults are the real ones; tests use a unique suffix per test so that
    they can share one broker without seeing each other's messages."""

    raw: str = TOPIC_RAW
    dlq: str = TOPIC_DLQ
    position: str = TOPIC_POSITION
    static: str = TOPIC_STATIC

    @classmethod
    def with_suffix(cls, suffix: str) -> Topics:
        return cls(
            f"{TOPIC_RAW}.{suffix}",
            f"{TOPIC_DLQ}.{suffix}",
            f"{TOPIC_POSITION}.{suffix}",
            f"{TOPIC_STATIC}.{suffix}",
        )


BATCH_SECONDS = Histogram(
    "harbor_processor_batch_seconds",
    "Time to process one batch of records: normalise, write to the database, publish.",
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)

log = get_logger(__name__)


class Consumer(Protocol):
    async def getmany(self, *, timeout_ms: int, max_records: int) -> dict[Any, list[Any]]: ...
    async def commit(self) -> None: ...


class Sink(Protocol):
    async def save(
        self, positions: Sequence[PositionRecord], statics: Sequence[StaticRecord]
    ) -> None: ...


class Publisher(Protocol):
    async def publish(self, topic: str, envelope: Envelope) -> asyncio.Future[Any]: ...

    async def publish_raw(
        self, topic: str, *, key: bytes | None, value: bytes | None,
        headers: Sequence[tuple[str, bytes]] = (),
    ) -> asyncio.Future[Any]: ...  # fmt: skip


@dataclass(frozen=True, slots=True)
class Failure:
    record: Any
    error_type: str
    error_message: str


def _failure(record: Any, exc: BaseException) -> Failure:
    return Failure(record, type(exc).__name__, str(exc)[:500])


class Processor:
    def __init__(
        self,
        *,
        consumer: Consumer,
        store: Sink,
        publisher: Publisher,
        stop: asyncio.Event,
        retrier: Retrier | None = None,
        topics: Topics | None = None,
        batch_size: int = 500,
        poll_ms: int = 500,
    ) -> None:
        self._consumer = consumer
        self._store = store
        self._publisher = publisher
        self._stop = stop
        self._retrier = retrier or Retrier(stop)
        self._topics = topics or Topics()
        self._batch_size = batch_size
        self._poll_ms = poll_ms
        self.stats: Counter[str] = Counter()
        register_counters(
            "harbor_processor_events",
            "What the processor did with the records it consumed.",
            lambda: self.stats,
        )

    async def run(self) -> None:
        last_report = time.monotonic()
        while not self._stop.is_set():
            batches = await self._consumer.getmany(
                timeout_ms=self._poll_ms, max_records=self._batch_size
            )
            records = [r for partition_records in batches.values() for r in partition_records]
            if records:
                try:
                    with BATCH_SECONDS.time():
                        await self.handle_batch(records)
                except Interrupted:
                    log.warning("interrupted_before_commit", batch=len(records))
                    return
                await self._consumer.commit()
            if time.monotonic() - last_report >= 10:
                log.info("process_stats", **self.stats)
                last_report = time.monotonic()
        log.info("process_stats", **self.stats)

    async def handle_batch(self, records: Sequence[Any]) -> None:
        positions: list[tuple[Any, PositionRecord]] = []
        statics: list[tuple[Any, StaticRecord]] = []
        failures: list[Failure] = []

        for record in records:
            try:
                decoded = self._decode(record)
            except ValueError as exc:  # bad JSON, contract violation, InvalidMessage
                failures.append(_failure(record, exc))
                continue
            if decoded is None:
                self.stats["discarded_no_position"] += 1
            elif isinstance(decoded, PositionRecord):
                positions.append((record, decoded))
            else:
                statics.append((record, decoded))

        failures += await self._persist_with_isolation(positions, statics)
        await self._dead_letter(failures)

    def _decode(self, record: Any) -> PositionRecord | StaticRecord | None:
        event = json.loads(record.value)
        if not isinstance(event, dict):
            raise InvalidMessage("event is not a JSON object")
        validate_event(event)
        if event["event_type"] != "ais.raw":
            raise InvalidMessage(f"unexpected event_type {event['event_type']!r}")
        if event["payload"]["msg_type"] == "ShipStaticData":
            return normalize_static(event)
        return normalize_position(event)

    # -- writing ---------------------------------------------------------------------------

    async def _persist_with_isolation(
        self,
        positions: list[tuple[Any, PositionRecord]],
        statics: list[tuple[Any, StaticRecord]],
    ) -> list[Failure]:
        """Write the batch in one transaction; if PostgreSQL rejects the data, find the culprit.

        One poisoned message must not block 499 good ones, nor be lost: on a permanent database
        error the batch is retried message by message and only the bad ones go to the DLQ.
        """
        if not positions and not statics:
            return []
        try:
            await self._retrier.run(lambda: self._write(positions, statics))
        except Interrupted:
            raise
        except Exception as exc:
            if is_permanent_db_error(exc):
                return await self._isolate(positions, statics)
            if is_transient(exc):  # retries exhausted: do not block the partition
                log.error("retries_exhausted", error=repr(exc), batch=len(positions) + len(statics))
                return [_failure(r, exc) for r, _ in [*positions, *statics]]
            raise
        return []

    async def _isolate(
        self,
        positions: list[tuple[Any, PositionRecord]],
        statics: list[tuple[Any, StaticRecord]],
    ) -> list[Failure]:
        failures: list[Failure] = []
        for record, item in [*positions, *statics]:
            one_position = [(record, item)] if isinstance(item, PositionRecord) else []
            one_static = [(record, item)] if isinstance(item, StaticRecord) else []

            async def write_one(
                p: list[tuple[Any, PositionRecord]] = one_position,
                s: list[tuple[Any, StaticRecord]] = one_static,
            ) -> None:
                await self._write(p, s)

            try:
                await self._retrier.run(write_one)
            except Interrupted:
                raise
            except Exception as exc:
                if is_permanent_db_error(exc) or is_transient(exc):
                    failures.append(_failure(record, exc))
                else:
                    raise
        return failures

    async def _write(
        self,
        positions: Sequence[tuple[Any, PositionRecord]],
        statics: Sequence[tuple[Any, StaticRecord]],
    ) -> None:
        """Database write + derived events: one retryable unit (both parts are idempotent)."""
        pos = [p for _, p in positions]
        sta = [s for _, s in statics]
        await self._store.save(pos, sta)
        futures = [
            await self._publisher.publish(self._topics.position, position_event(p)) for p in pos
        ]
        futures += [
            await self._publisher.publish(self._topics.static, static_event(s)) for s in sta
        ]
        await asyncio.gather(*futures)  # raises if Kafka did not acknowledge
        self.stats["positions"] += len(pos)
        self.stats["statics"] += len(sta)

    # -- dead letters ----------------------------------------------------------------------

    async def _dead_letter(self, failures: Sequence[Failure]) -> None:
        if not failures:
            return
        failed_at = datetime.now(UTC).isoformat()
        futures = []
        for failure in failures:
            record = failure.record
            headers = [
                ("error_type", failure.error_type.encode()),
                ("error_message", failure.error_message.encode()),
                ("failed_at", failed_at.encode()),
                ("original_topic", record.topic.encode()),
                ("original_partition", str(record.partition).encode()),
                ("original_offset", str(record.offset).encode()),
            ]
            futures.append(
                await self._publisher.publish_raw(
                    self._topics.dlq, key=record.key, value=record.value, headers=headers
                )
            )
            log.warning(
                "dead_lettered",
                error_type=failure.error_type,
                error=failure.error_message,
                partition=record.partition,
                offset=record.offset,
            )
        await asyncio.gather(*futures)
        self.stats["dead_lettered"] += len(failures)
