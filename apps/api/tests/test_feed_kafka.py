"""The live feed against a real Kafka broker."""

import asyncio
import contextlib
from datetime import UTC, datetime

import pytest

from harbor_api.kafka_feed import TOPIC_POSITION, TOPIC_STATIC, run_feed_forever
from harbor_api.live import Client, LiveHub
from harbor_common.envelope import Envelope, make_event_id
from harbor_common.kafka import EventProducer

pytestmark = pytest.mark.integration
WHEN = datetime(2026, 12, 9, 11, 32, 10, 500000, tzinfo=UTC)


def event(kind: str, payload: dict[str, object]) -> Envelope:
    return Envelope(
        event_id=make_event_id(
            source="simulator", mmsi=710000001, occurred_at=WHEN, lat=None, lon=None, msg_type=kind
        ),
        event_type=kind,
        source="simulator",
        occurred_at=WHEN,
        ingested_at=WHEN,
        mmsi=710000001,
        payload=payload,
    )


POSITION = event(
    "vessel.position",
    {
        "lat": -23.98, "lon": -46.3, "sog_kn": 11.2, "cog_deg": 90.0, "heading_deg": 88,
        "nav_status": 0, "ship_class": "A",
    },
)  # fmt: skip
STATIC = event(
    "vessel.static",
    {
        "imo": 9100001, "name": "MSC SANTOS", "callsign": "KOSC4", "ship_type": 70,
        "ship_type_group": "cargo", "length_m": 300.0, "beam_m": 40.0, "draught_m": 12.0,
        "destination": "BRSSZ", "eta": None,
    },
)  # fmt: skip


async def test_events_published_to_kafka_reach_the_clients_of_the_hub(kafka_bootstrap: str) -> None:
    producer = EventProducer(kafka_bootstrap, validate=False)
    await producer.start()
    # Static data is read from the beginning of its (compacted) topic, so it can predate the API.
    await (await producer.publish(TOPIC_STATIC, STATIC))

    hub, stop = LiveHub(), asyncio.Event()
    client = Client()
    client.bbox = (-46.45, -24.10, -46.20, -23.85)
    hub.register(client)
    feed = asyncio.create_task(run_feed_forever(kafka_bootstrap, hub, stop))
    try:
        # Positions are read from "now": keep publishing until the consumer has joined.
        for _ in range(60):
            await (await producer.publish(TOPIC_POSITION, POSITION))
            await asyncio.sleep(0.5)
            hub.flush()
            if client.event.is_set():
                break
        frame, statics = client.take()
    finally:
        stop.set()
        await asyncio.wait_for(feed, timeout=15)
        await producer.stop()

    assert frame is not None
    (item,) = frame["items"]
    assert (item["mmsi"], item["lat"], item["sog"], item["hdg"], item["t"]) == (
        710000001, -23.98, 11.2, 88, int(WHEN.timestamp()),
    )  # fmt: skip
    assert [s["name"] for s in statics] == ["MSC SANTOS"]


async def test_the_api_keeps_running_when_kafka_is_down() -> None:
    hub, stop = LiveHub(), asyncio.Event()
    feed = asyncio.create_task(run_feed_forever("127.0.0.1:1", hub, stop))  # nothing listens
    await asyncio.sleep(1.0)
    assert not feed.done()  # it is retrying, not dead
    stop.set()
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(feed, timeout=15)
    assert feed.done() and feed.exception() is None
