import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from harbor_common.contracts import validate_event
from harbor_common.envelope import Envelope
from harbor_ingestor.pipeline import TOPIC_AIS_RAW, pump, report_stats, run_simulator, to_envelope
from harbor_ingestor.simulator import Simulator

START = datetime(2026, 12, 9, 12, 0, 0, tzinfo=UTC)


class RecordingPublisher:
    def __init__(self) -> None:
        self.sent: list[tuple[str, Envelope]] = []
        self.delivered = 0
        self.failed = 0

    async def publish(self, topic: str, envelope: Envelope) -> asyncio.Future[Any]:
        self.sent.append((topic, envelope))
        self.delivered += 1
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        future.set_result(None)
        return future


async def test_pump_publishes_valid_envelopes_to_the_raw_topic() -> None:
    simulator = Simulator(seed=42, vessels=20, start=START)
    publisher = RecordingPublisher()

    count = await pump(simulator, publisher, START + timedelta(minutes=5))

    assert count == len(publisher.sent) > 100
    for topic, envelope in publisher.sent:
        assert topic == TOPIC_AIS_RAW
        assert envelope.source == "simulator"
        validate_event(envelope.to_dict())


async def test_pump_only_publishes_what_is_due() -> None:
    simulator = Simulator(seed=42, vessels=20, start=START)
    publisher = RecordingPublisher()

    first = await pump(simulator, publisher, START + timedelta(minutes=1))
    again = await pump(simulator, publisher, START + timedelta(minutes=1))
    later = await pump(simulator, publisher, START + timedelta(minutes=2))

    assert first > 0
    assert again == 0  # nothing new at the same instant
    assert later > 0


async def test_same_run_produces_the_same_event_ids() -> None:
    ids = []
    for _ in range(2):
        publisher = RecordingPublisher()
        await pump(
            Simulator(seed=42, vessels=20, start=START), publisher, START + timedelta(minutes=3)
        )
        ids.append([e.event_id for _, e in publisher.sent])
    assert ids[0] == ids[1]
    assert len(set(ids[0])) == len(ids[0])  # and no two messages share an id


def test_to_envelope_uses_the_virtual_time_not_the_wall_clock() -> None:
    simulator = Simulator(seed=42, vessels=10, start=START)
    message = simulator.advance_to(START + timedelta(seconds=30))[0]
    envelope = to_envelope(message)
    assert envelope.occurred_at == message.occurred_at
    assert START <= envelope.occurred_at <= START + timedelta(seconds=30)


async def test_run_simulator_streams_until_stopped() -> None:
    simulator = Simulator(seed=42, vessels=20, start=START)
    publisher = RecordingPublisher()
    stop = asyncio.Event()

    task = asyncio.create_task(run_simulator(simulator, publisher, stop, speed=600.0, tick_s=0.02))
    await asyncio.sleep(0.3)  # ~3 virtual minutes at 600x
    stop.set()
    await asyncio.wait_for(task, timeout=2)

    assert len(publisher.sent) > 50
    times = [e.occurred_at for _, e in publisher.sent]
    assert times == sorted(times)  # published in virtual-time order


async def test_run_simulator_stops_promptly() -> None:
    simulator = Simulator(seed=42, vessels=10, start=START)
    stop = asyncio.Event()
    stop.set()
    await asyncio.wait_for(
        run_simulator(simulator, RecordingPublisher(), stop, tick_s=5.0), timeout=1
    )


async def test_report_stats_exits_when_stopped() -> None:
    stop = asyncio.Event()
    task = asyncio.create_task(report_stats(RecordingPublisher(), stop, interval_s=60))
    await asyncio.sleep(0)
    stop.set()
    await asyncio.wait_for(task, timeout=1)
