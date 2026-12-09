"""The processing loop with fake consumer, store and publisher (no Docker needed)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

import asyncpg
import pytest
from aiokafka.errors import KafkaConnectionError
from factories import position_value, record, static_value

from harbor_common.envelope import Envelope
from harbor_processor.normalize import PositionRecord, StaticRecord
from harbor_processor.retry import Interrupted, Retrier
from harbor_processor.service import TOPIC_DLQ, Processor


class FakeConsumer:
    """Serves the given batches once, then asks the processor to stop."""

    def __init__(self, batches: list[list[Any]], stop: asyncio.Event, log: list[str]) -> None:
        self._batches = batches
        self._stop = stop
        self._log = log

    async def getmany(self, *, timeout_ms: int, max_records: int) -> dict[Any, list[Any]]:
        if not self._batches:
            self._stop.set()
            return {}
        return {"tp": self._batches.pop(0)}

    async def commit(self) -> None:
        self._log.append("commit")


class FakeStore:
    def __init__(self, log: list[str]) -> None:
        self.saved_positions: list[PositionRecord] = []
        self.saved_statics: list[StaticRecord] = []
        self.errors: list[BaseException] = []  # raised one per call, in order
        self.poison_mmsi: set[int] = set()  # a permanent database error for these vessels
        self.calls = 0
        self._log = log

    async def save(
        self, positions: Sequence[PositionRecord], statics: Sequence[StaticRecord]
    ) -> None:
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        if any(p.mmsi in self.poison_mmsi for p in positions):
            raise asyncpg.CheckViolationError("no partition of relation found for row")
        self._log.append("save")
        self.saved_positions += positions
        self.saved_statics += statics


class FakePublisher:
    def __init__(self, log: list[str]) -> None:
        self.events: list[tuple[str, Envelope]] = []
        self.raw: list[dict[str, Any]] = []
        self.fail_next: list[BaseException] = []
        self._log = log

    async def publish(self, topic: str, envelope: Envelope) -> asyncio.Future[Any]:
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        if self.fail_next:
            future.set_exception(self.fail_next.pop(0))
        else:
            future.set_result(None)
            self.events.append((topic, envelope))
            self._log.append("publish")
        return future

    async def publish_raw(
        self, topic: str, *, key: bytes | None, value: bytes | None,
        headers: Sequence[tuple[str, bytes]] = (),
    ) -> asyncio.Future[Any]:  # fmt: skip
        self.raw.append({"topic": topic, "key": key, "value": value, "headers": dict(headers)})
        self._log.append("dlq")
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        future.set_result(None)
        return future


class Harness:
    def __init__(self, batches: list[list[Any]]) -> None:
        self.log: list[str] = []
        self.stop = asyncio.Event()
        self.store = FakeStore(self.log)
        self.publisher = FakePublisher(self.log)
        self.processor = Processor(
            consumer=FakeConsumer(batches, self.stop, self.log),
            store=self.store,
            publisher=self.publisher,
            stop=self.stop,
            retrier=Retrier(self.stop, initial=0.001, cap=0.002, jitter=0),
        )

    async def run(self) -> None:
        await asyncio.wait_for(self.processor.run(), timeout=5)


async def test_good_messages_are_saved_published_and_committed() -> None:
    h = Harness([[record(position_value(), 0), record(static_value(), 1)]])
    await h.run()

    assert len(h.store.saved_positions) == 1 and len(h.store.saved_statics) == 1
    topics = sorted(t for t, _ in h.publisher.events)
    assert topics == ["vessel.position.v1", "vessel.static.v1"]
    assert h.publisher.raw == []


async def test_the_offset_is_committed_only_after_write_and_publish() -> None:
    h = Harness([[record(position_value())]])
    await h.run()
    assert h.log == ["save", "publish", "commit"]


async def test_an_invalid_payload_goes_to_the_dlq_with_headers_and_the_rest_continues() -> None:
    good, bad = record(position_value(), offset=10), record(b"{not json", offset=11, partition=3)
    h = Harness([[bad, good]])
    await h.run()

    assert len(h.store.saved_positions) == 1  # the good one was not blocked
    (dead,) = h.publisher.raw
    assert dead["topic"] == TOPIC_DLQ
    assert dead["value"] == b"{not json"  # the original bytes, untouched
    headers = dead["headers"]
    assert headers["error_type"] == b"JSONDecodeError"
    assert headers["original_topic"] == b"ais.raw.v1"
    assert (headers["original_partition"], headers["original_offset"]) == (b"3", b"11")
    assert "failed_at" in headers
    assert headers["error_message"]
    assert h.log[-1] == "commit"


async def test_a_contract_violation_is_dead_lettered() -> None:
    h = Harness([[record(position_value().replace(b'"mmsi":710000001', b'"mmsi":0'))]])
    await h.run()
    (dead,) = h.publisher.raw
    assert dead["headers"]["error_type"] == b"ContractViolation"
    assert h.store.calls == 0


async def test_a_message_without_a_report_is_dead_lettered_as_invalid() -> None:
    from factories import T0

    from harbor_common.envelope import build_ais_raw

    value = build_ais_raw(
        source="simulator", mmsi=710000001, occurred_at=T0, msg_type="PositionReport", raw={}
    ).to_json_bytes()
    h = Harness([[record(value)]])
    await h.run()
    assert h.publisher.raw[0]["headers"]["error_type"] == b"InvalidMessage"


async def test_unavailable_position_is_discarded_without_dlq() -> None:
    h = Harness([[record(position_value(lat=91.0))]])
    await h.run()
    assert h.store.calls == 0 and h.publisher.raw == []
    assert h.processor.stats["discarded_no_position"] == 1
    assert h.log == ["commit"]  # still consumed


async def test_database_outage_is_retried_without_committing_until_it_returns() -> None:
    h = Harness([[record(position_value())]])
    h.store.errors = [ConnectionRefusedError("db down")] * 12  # far more than 5 attempts
    await h.run()

    assert h.store.calls == 13  # kept trying past 5 attempts: an outage is never given up on
    assert len(h.store.saved_positions) == 1
    assert h.publisher.raw == []  # nothing dead-lettered
    assert h.log.index("commit") > h.log.index("save")


@pytest.mark.parametrize(
    "error",
    [asyncpg.PostgresConnectionError("lost"), asyncpg.CannotConnectNowError("starting up")],
)
async def test_postgres_connection_errors_count_as_outage(error: Exception) -> None:
    h = Harness([[record(position_value())]])
    h.store.errors = [error] * 8
    await h.run()
    assert len(h.store.saved_positions) == 1 and h.publisher.raw == []


async def test_kafka_being_unavailable_is_retried_as_well() -> None:
    h = Harness([[record(position_value())]])
    h.publisher.fail_next = [KafkaConnectionError("broker down")] * 3
    await h.run()
    assert len(h.publisher.events) == 1  # the write is repeated, it is idempotent
    assert h.publisher.raw == []


async def test_a_transient_error_that_never_clears_goes_to_the_dlq_after_5_attempts() -> None:
    h = Harness([[record(position_value(), offset=7)]])
    h.store.errors = [asyncpg.DeadlockDetectedError("deadlock")] * 50
    await h.run()

    assert h.store.calls == 5
    (dead,) = h.publisher.raw
    assert dead["headers"]["error_type"] == b"DeadlockDetectedError"
    assert h.log[-1] == "commit"  # the partition keeps moving


async def test_a_poisoned_message_is_isolated_and_the_others_are_saved() -> None:
    batch = [
        record(position_value(710000001), 0, mmsi=710000001),
        record(position_value(710000002), 1, mmsi=710000002),  # the database rejects this one
        record(position_value(710000003), 2, mmsi=710000003),
    ]
    h = Harness([batch])
    h.store.poison_mmsi = {710000002}
    await h.run()

    assert sorted(p.mmsi for p in h.store.saved_positions) == [710000001, 710000003]
    (dead,) = h.publisher.raw
    assert dead["headers"]["error_type"] == b"CheckViolationError"
    assert dead["headers"]["original_offset"] == b"1"
    assert len(h.publisher.events) == 2  # derived events only for what was stored


async def test_an_unexpected_exception_is_not_swallowed_into_the_dlq() -> None:
    h = Harness([[record(position_value())]])
    h.store.errors = [RuntimeError("bug in our code")]
    with pytest.raises(RuntimeError):
        await h.run()
    assert "commit" not in h.log and h.publisher.raw == []


async def test_shutdown_during_an_outage_leaves_the_batch_uncommitted() -> None:
    h = Harness([[record(position_value())]])
    h.store.errors = [ConnectionRefusedError("db down")] * 1000

    async def stop_soon() -> None:
        await asyncio.sleep(0.05)
        h.stop.set()

    stopper = asyncio.create_task(stop_soon())
    await h.run()  # returns instead of hanging forever
    await stopper

    assert "commit" not in h.log  # Kafka will redeliver after the restart
    assert h.publisher.raw == []


async def test_retrier_raises_interrupted_when_stopped_during_an_outage() -> None:
    stop = asyncio.Event()
    stop.set()
    retrier = Retrier(stop, initial=0.001, cap=0.002)

    async def always_down() -> None:
        raise ConnectionRefusedError

    with pytest.raises(Interrupted):
        await retrier.run(always_down)


async def test_retrier_awaits_a_lambda_that_returns_a_coroutine() -> None:
    # Regression: tenacity only awaits `async def` functions, so a bare lambda used to leave the
    # coroutine unawaited and the operation silently never ran.
    ran: list[int] = []

    async def work() -> int:
        ran.append(1)
        return 42

    assert await Retrier(asyncio.Event()).run(lambda: work()) == 42  # noqa: PLW0108
    assert ran == [1]
