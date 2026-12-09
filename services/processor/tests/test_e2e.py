"""End to end with everything real: Kafka and PostGIS in containers, the production `serve()`.

These are the scenarios of docs/TESTES.md > Processor that only make sense with the real
systems: a restart in the middle of a batch, the dead-letter round trip, a database outage.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import asyncpg
import pytest
from aiokafka import AIOKafkaConsumer
from factories import T0, position_value
from processor_support import TcpProxy

from harbor_common.contracts import validate_event
from harbor_common.envelope import format_ts
from harbor_common.kafka import EventProducer
from harbor_ingestor.pipeline import to_envelope
from harbor_ingestor.simulator import Simulator
from harbor_processor.main import serve
from harbor_processor.partitions import ensure_partitions
from harbor_processor.reprocess import partitions_of, reprocess
from harbor_processor.retry import Retrier
from harbor_processor.service import Topics

pytestmark = pytest.mark.integration


async def wait_until(
    check: Callable[[], Awaitable[bool]], *, within: float = 45.0, what: str = "condition"
) -> None:
    deadline = asyncio.get_running_loop().time() + within
    while not await check():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"timed out after {within}s waiting for {what}")
        await asyncio.sleep(0.1)


class Db:
    """Direct (not through the processor) view of the database."""

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    async def scalar(self, sql: str) -> Any:
        conn = await asyncpg.connect(self.dsn)
        try:
            return await conn.fetchval(sql)
        finally:
            await conn.close()

    async def positions(self) -> int:
        return int(await self.scalar("SELECT count(*) FROM positions"))


@pytest.fixture
def db(clean_db: str) -> Db:
    return Db(clean_db)


class Running:
    """A processor running as a background task."""

    def __init__(self, *, fast_retries: bool = False, **kwargs: Any) -> None:
        self.stop = asyncio.Event()
        if fast_retries:  # outage tests should not wait the production 8 s between attempts
            kwargs["retrier"] = Retrier(self.stop, initial=0.2, cap=1.0)
        self.task = asyncio.create_task(serve(stop=self.stop, **kwargs))

    async def shutdown(self) -> None:
        self.stop.set()
        await asyncio.wait_for(self.task, timeout=20)

    async def crash(self) -> None:
        """Abrupt death: no graceful shutdown, nothing committed beyond what already was."""
        self.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.task


@pytest.fixture
async def producer(kafka_bootstrap: str) -> AsyncIterator[EventProducer]:
    producer = EventProducer(kafka_bootstrap, validate=False, client_id="test-producer")
    await producer.start()
    yield producer
    await producer.stop()


async def send_raw(producer: EventProducer, topic: str, values: list[bytes], mmsi: int = 0) -> None:
    futures = []
    for index, value in enumerate(values):
        key = str(mmsi or 710000001 + index % 20).encode()
        futures.append(await producer.publish_raw(topic, key=key, value=value))
    await asyncio.gather(*futures)


async def read_topic(bootstrap: str, topic: str) -> list[Any]:
    """Everything currently in a topic, read from the beginning without joining a group."""
    consumer: Any = AIOKafkaConsumer(bootstrap_servers=bootstrap, group_id=None)
    await consumer.start()
    try:
        partitions = await partitions_of(bootstrap, topic)
        consumer.assign(partitions)
        await consumer.seek_to_beginning(*partitions)
        end = await consumer.end_offsets(partitions)
        out: list[Any] = []
        while sum(end.values()) > len(out):
            for batch in (await consumer.getmany(timeout_ms=1000)).values():
                out += batch
        return out
    finally:
        await consumer.stop()


def kwargs_for(kafka: str, dsn: str, topics: Topics) -> dict[str, Any]:
    return {"bootstrap": kafka, "dsn": dsn, "topics": topics, "group_id": f"g-{topics.raw}"}


# --------------------------------------------------------------------------------------------


async def test_simulator_traffic_ends_up_in_the_database_and_the_derived_topics(
    kafka_bootstrap: str, producer: EventProducer, topics: Topics, db: Db, clean_db: str
) -> None:
    start = datetime.now(UTC)
    messages = Simulator(seed=7, vessels=30, start=start).advance_to(start + timedelta(seconds=120))
    positions = [m for m in messages if m.msg_type == "PositionReport"]
    statics = [m for m in messages if m.msg_type == "ShipStaticData"]
    assert positions and statics
    expected = len({(m.mmsi, format_ts(m.occurred_at)) for m in positions})
    for message in messages:
        await producer.publish(topics.raw, to_envelope(message))

    running = Running(**kwargs_for(kafka_bootstrap, clean_db, topics))
    await wait_until(lambda: _count_is(db, expected), what=f"{expected} positions")
    await running.shutdown()

    assert await db.scalar("SELECT count(*) FROM vessel_last_position") == len(
        {m.mmsi for m in positions}
    )
    assert await db.scalar("SELECT count(*) FROM vessels WHERE name IS NOT NULL") == len(
        {m.mmsi for m in statics}
    )
    position_events = await read_topic(kafka_bootstrap, topics.position)
    static_events = await read_topic(kafka_bootstrap, topics.static)
    for record_ in [*position_events, *static_events]:
        validate_event(json.loads(record_.value))
    assert len(position_events) == len(positions) and len(static_events) == len(statics)
    assert await read_topic(kafka_bootstrap, topics.dlq) == []


async def _count_is(db: Db, expected: int) -> bool:
    return await db.positions() >= expected


async def test_a_crash_in_the_middle_of_the_stream_loses_nothing_and_duplicates_nothing(
    kafka_bootstrap: str, producer: EventProducer, topics: Topics, db: Db, clean_db: str
) -> None:
    total = 6000  # 20 vessels x 300 seconds
    values = [position_value(710000001 + i % 20, i // 20) for i in range(total)]
    await send_raw(producer, topics.raw, values)
    kwargs = kwargs_for(kafka_bootstrap, clean_db, topics)

    first = Running(**kwargs)
    await wait_until(lambda: _count_is(db, 1), what="the first rows")
    await first.crash()  # killed while it is still working through the backlog
    after_crash = await db.positions()

    second = Running(**kwargs)  # same consumer group: resumes from the last committed offset
    await wait_until(lambda: _count_is(db, total), what=f"all {total} positions")
    await second.shutdown()

    print(f"rows at crash time: {after_crash} of {total}")
    assert await db.positions() == total  # nothing lost, and the primary key forbids duplicates
    ids = {
        json.loads(r.value)["event_id"] for r in await read_topic(kafka_bootstrap, topics.position)
    }
    assert len(ids) == total  # every position was published downstream at least once


async def test_poison_messages_go_to_the_dlq_and_come_back_after_the_fix(
    kafka_bootstrap: str, producer: EventProducer, topics: Topics, db: Db, clean_db: str
) -> None:
    far_future = T0 + timedelta(days=40)  # no partition exists for that day yet
    far_day: date = far_future.date()
    await send_raw(
        producer,
        topics.raw,
        [
            position_value(710000001, 0),
            b"{this is not json",
            position_value(710000002, 40 * 86400),
        ],
    )
    running = Running(**kwargs_for(kafka_bootstrap, clean_db, topics))
    await wait_until(lambda: _dlq_has(kafka_bootstrap, topics, 2), what="2 dead letters", within=60)

    dead = {
        dict(r.headers)["error_type"].decode(): dict(r.headers)
        for r in await read_topic(kafka_bootstrap, topics.dlq)
    }
    assert set(dead) == {"JSONDecodeError", "CheckViolationError"}
    for headers in dead.values():
        assert headers["original_topic"] == topics.raw.encode()
        assert {"error_message", "failed_at", "original_partition", "original_offset"} <= set(
            headers
        )
    assert await db.positions() == 1  # the good message was not held back by the bad ones

    # The fix: create the missing partition. Then replay only that kind of failure.
    conn = await asyncpg.connect(clean_db)
    try:
        await ensure_partitions(conn, far_day, behind=0, ahead=0)
    finally:
        await conn.close()
    counts = await reprocess(kafka_bootstrap, error_type="CheckViolationError", topics=topics)
    assert (counts["republished"], counts["skipped"]) == (1, 1)
    await wait_until(lambda: _count_is(db, 2), what="the replayed message")

    await reprocess(kafka_bootstrap, error_type="CheckViolationError", topics=topics)  # again
    await asyncio.sleep(1.0)
    await running.shutdown()
    assert await db.positions() == 2  # idempotent: replaying twice adds nothing


async def _dlq_has(bootstrap: str, topics: Topics, n: int) -> bool:
    return len(await read_topic(bootstrap, topics.dlq)) >= n


async def test_a_database_outage_pauses_the_consumer_and_nothing_is_lost(
    kafka_bootstrap: str,
    producer: EventProducer,
    topics: Topics,
    db: Db,
    db_proxy: TcpProxy,
    postgres_dsn: str,
) -> None:
    through_proxy = f"postgresql://harbor:harbor@127.0.0.1:{db_proxy.port}/harbor"
    running = Running(**kwargs_for(kafka_bootstrap, through_proxy, topics), fast_retries=True)

    await send_raw(producer, topics.raw, [position_value(710000001 + i, 0) for i in range(50)])
    await wait_until(lambda: _count_is(db, 50), what="the first 50 rows")

    await db_proxy.stop()  # the database "goes down"
    await send_raw(producer, topics.raw, [position_value(710000001 + i, 60) for i in range(50)])
    await asyncio.sleep(3.0)
    assert await db.positions() == 50  # nothing got through, and nothing was thrown away
    assert await read_topic(kafka_bootstrap, topics.dlq) == []  # an outage is not a poison pill

    await db_proxy.start()  # the database is back
    await wait_until(lambda: _count_is(db, 100), what="the backlog after recovery")
    await running.shutdown()
    assert await db.positions() == 100
    assert await read_topic(kafka_bootstrap, topics.dlq) == []
