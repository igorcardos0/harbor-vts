"""Real Kafka + real PostGIS: positions in, alerts out (in the database and on the topic)."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest
from aiokafka import AIOKafkaConsumer
from alert_factories import M_PER_DEG_LAT, nm_north

from harbor_alerts.engine import AlertEngine
from harbor_alerts.main import serve
from harbor_common.contracts import validate_event
from harbor_common.envelope import Envelope, make_event_id
from harbor_common.kafka import EventProducer

pytestmark = pytest.mark.integration


def position_event(
    mmsi: int, when: datetime, lat: float, lon: float, sog: float, cog: float
) -> Envelope:
    return Envelope(
        event_id=make_event_id(
            source="simulator",
            mmsi=mmsi,
            occurred_at=when,
            lat=lat,
            lon=lon,
            msg_type="vessel.position",
        ),
        event_type="vessel.position",
        source="simulator",
        occurred_at=when,
        ingested_at=when,
        mmsi=mmsi,
        payload={
            "lat": lat, "lon": lon, "sog_kn": sog, "cog_deg": cog, "heading_deg": int(cog) % 360,
            "nav_status": 0, "ship_class": "A",
        },
    )  # fmt: skip


async def test_a_collision_course_becomes_an_alert_in_the_database_and_on_the_topic(
    clean_db: str, kafka_bootstrap: str, topics: tuple[str, str]
) -> None:
    position_topic, alert_topic = topics
    stop = asyncio.Event()
    service_task = asyncio.create_task(
        serve(
            bootstrap=kafka_bootstrap, dsn=clean_db, stop=stop, group_id=f"g-{position_topic}",
            topic=position_topic, from_start=True, alert_topic=alert_topic, engine=AlertEngine(),
        )
    )  # fmt: skip
    watcher = AIOKafkaConsumer(
        alert_topic, bootstrap_servers=kafka_bootstrap, auto_offset_reset="earliest",
        group_id=None,
    )  # fmt: skip
    await watcher.start()
    producer = EventProducer(kafka_bootstrap, validate=True)
    await producer.start()
    try:
        now = datetime.now(UTC).replace(microsecond=0)
        offset = 0.1 * 1852 / (M_PER_DEG_LAT * 0.9135)  # 0.1 NM east, in degrees of longitude
        for second in range(0, 6):
            when = now + timedelta(seconds=second)
            await (
                await producer.publish(position_topic, position_event(1, when, -24.0, -46.3, 10, 0))
            )
            await (
                await producer.publish(
                    position_topic,
                    position_event(2, when, nm_north(-24.0, 4.0), -46.3 + offset, 10, 180),
                )
            )
        message = await asyncio.wait_for(watcher.getone(), timeout=30)
    finally:
        stop.set()
        await asyncio.wait_for(service_task, timeout=20)
        await producer.stop()
        await watcher.stop()

    event = json.loads(message.value)
    validate_event(event)  # it honours the alert.v1 contract
    payload = event["payload"]
    assert (payload["type"], payload["change"], payload["state"]) == (
        "collision_risk",
        "opened",
        "open",
    )
    assert payload["dedup_key"] == "cpa:1:2" and payload["data"]["cpa_nm"] == pytest.approx(
        0.1, rel=0.05
    )
    assert message.key == b"cpa:1:2"

    conn = await asyncpg.connect(clean_db)
    try:
        (row,) = await conn.fetch("SELECT * FROM alerts")
    finally:
        await conn.close()
    assert str(row["id"]) == payload["alert_id"] and row["mmsi"] == 1 and row["other_mmsi"] == 2


async def test_the_engine_survives_a_malformed_message_and_keeps_going(
    clean_db: str, kafka_bootstrap: str, topics: tuple[str, str]
) -> None:
    position_topic, alert_topic = topics
    stop = asyncio.Event()
    task = asyncio.create_task(
        serve(
            bootstrap=kafka_bootstrap, dsn=clean_db, stop=stop, group_id=f"g-{position_topic}",
            topic=position_topic, from_start=True, alert_topic=alert_topic,
        )
    )  # fmt: skip
    producer = EventProducer(kafka_bootstrap, validate=False)
    await producer.start()
    try:
        await (await producer.publish_raw(position_topic, key=b"1", value=b"{not json"))
        await asyncio.sleep(3)
        assert not task.done()
    finally:
        stop.set()
        service = await asyncio.wait_for(task, timeout=20)
        await producer.stop()
    assert service.stats["skipped"] == 1
