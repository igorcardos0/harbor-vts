import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import pytest

from harbor_common.contracts import ContractViolation
from harbor_common.envelope import Envelope, build_ais_raw
from harbor_common.kafka import EventProducer


class FakeAIOKafkaProducer:
    """Records what would be sent; each send returns a future the test can resolve or fail."""

    def __init__(self) -> None:
        self.started = False
        self.stopped = False
        self.sent: list[dict[str, Any]] = []
        self.fail_with: Exception | None = None

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    async def flush(self) -> None:
        return None

    async def send(self, topic: str, **kwargs: Any) -> asyncio.Future[Any]:
        self.sent.append({"topic": topic, **kwargs})
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        if self.fail_with is not None:
            future.set_exception(self.fail_with)
        else:
            future.set_result(object())
        return future


def make_envelope(mmsi: int = 710000001) -> Envelope:
    return build_ais_raw(
        source="simulator",
        mmsi=mmsi,
        occurred_at=datetime(2026, 12, 9, 11, 32, 10, 123000, tzinfo=UTC),
        msg_type="PositionReport",
        raw={"MessageType": "PositionReport"},
        lat=-23.98,
        lon=-46.3,
    )


async def test_publish_keys_by_mmsi_and_sends_the_envelope_as_json() -> None:
    fake = FakeAIOKafkaProducer()
    producer = EventProducer("unused:9092", producer=fake)
    envelope = make_envelope(710000042)

    await producer.publish("ais.raw.v1", envelope)

    (call,) = fake.sent
    assert call["topic"] == "ais.raw.v1"
    assert call["key"] == b"710000042"
    assert json.loads(call["value"]) == envelope.to_dict()
    assert dict(call["headers"]) == {
        "event_id": envelope.event_id.encode(),
        "event_type": b"ais.raw",
        "schema_version": b"1",
    }


async def test_same_vessel_always_gets_the_same_key() -> None:
    fake = FakeAIOKafkaProducer()
    producer = EventProducer("unused:9092", producer=fake)
    await producer.publish("ais.raw.v1", make_envelope(710000001))
    await producer.publish("ais.raw.v1", make_envelope(710000001))
    assert {call["key"] for call in fake.sent} == {b"710000001"}


async def test_invalid_event_is_rejected_before_reaching_kafka() -> None:
    fake = FakeAIOKafkaProducer()
    producer = EventProducer("unused:9092", producer=fake)
    bad = Envelope(
        event_id="not-a-sha256",
        event_type="ais.raw",
        schema_version=1,
        source="simulator",
        occurred_at=datetime(2026, 12, 9, tzinfo=UTC),
        ingested_at=datetime(2026, 12, 9, tzinfo=UTC),
        mmsi=710000001,
        payload={"msg_type": "PositionReport", "raw": {}},
    )

    with pytest.raises(ContractViolation):
        await producer.publish("ais.raw.v1", bad)
    assert fake.sent == []


async def test_validation_can_be_disabled() -> None:
    fake = FakeAIOKafkaProducer()
    producer = EventProducer("unused:9092", validate=False, producer=fake)
    bad = make_envelope().model_copy(update={"event_id": "x"})
    await producer.publish("ais.raw.v1", bad)
    assert len(fake.sent) == 1


async def test_delivery_results_are_counted() -> None:
    fake = FakeAIOKafkaProducer()
    producer = EventProducer("unused:9092", producer=fake)

    for _ in range(3):
        future = await producer.publish("ais.raw.v1", make_envelope())
        await asyncio.wait([future])
    await asyncio.sleep(0)  # let the done-callbacks run
    assert (producer.delivered, producer.failed) == (3, 0)

    fake.fail_with = RuntimeError("broker down")
    future = await producer.publish("ais.raw.v1", make_envelope())
    await asyncio.wait([future])
    await asyncio.sleep(0)
    assert (producer.delivered, producer.failed) == (3, 1)


async def test_start_and_stop_are_delegated() -> None:
    fake = FakeAIOKafkaProducer()
    producer = EventProducer("unused:9092", producer=fake)
    await producer.start()
    await producer.stop()
    assert fake.started and fake.stopped


async def test_publish_raw_sends_invalid_bytes_untouched_with_headers() -> None:
    fake = FakeAIOKafkaProducer()
    producer = EventProducer("unused:9092", producer=fake)

    future = await producer.publish_raw(
        "ais.raw.v1.dlq", key=b"710000001", value=b"{not json", headers=[("error_type", b"X")]
    )
    await future
    await asyncio.sleep(0)  # let the delivery callback run

    (call,) = fake.sent
    assert call["topic"] == "ais.raw.v1.dlq"
    assert (call["key"], call["value"]) == (b"710000001", b"{not json")
    assert call["headers"] == [("error_type", b"X")]
    assert producer.delivered == 1
