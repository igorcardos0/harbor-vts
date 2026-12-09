"""Entry point: `python -m harbor_alerts`."""

from __future__ import annotations

import asyncio
import contextlib
import signal
import sys

from aiokafka import AIOKafkaConsumer

from harbor_alerts.engine import AlertEngine
from harbor_alerts.events import TOPIC_ALERT
from harbor_alerts.service import TOPIC_POSITION, AlertService
from harbor_alerts.store import Store
from harbor_common.kafka import EventProducer
from harbor_common.log import configure_logging, get_logger
from harbor_common.metrics import serve_metrics
from harbor_common.settings import Settings

GROUP_ID = "alert-engine"


async def serve(
    *,
    bootstrap: str,
    dsn: str,
    stop: asyncio.Event,
    group_id: str = GROUP_ID,
    topic: str = TOPIC_POSITION,
    from_start: bool = False,
    engine: AlertEngine | None = None,
    alert_topic: str = TOPIC_ALERT,
) -> AlertService:
    """Run until `stop` is set. Separate from `amain` so tests can run the real thing."""
    log = get_logger("harbor_alerts")
    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=bootstrap,
        group_id=group_id,
        client_id="harbor-alerts",
        enable_auto_commit=False,
        # A fresh group starts at "now": alerting on yesterday's positions would be noise.
        auto_offset_reset="earliest" if from_start else "latest",
    )
    producer = EventProducer(bootstrap, validate=True, client_id="harbor-alerts")
    store = await Store.connect(dsn)
    await producer.start()
    await consumer.start()
    service = AlertService(
        consumer=consumer,
        store=store,
        producer=producer,
        engine=engine or AlertEngine(),
        stop=stop,
        alert_topic=alert_topic,
    )
    log.info("alert_engine_started", bootstrap=bootstrap, topic=topic)
    try:
        await service.run()
    finally:
        with contextlib.suppress(Exception):
            await consumer.stop()
        with contextlib.suppress(Exception):
            await producer.stop()
        with contextlib.suppress(Exception):
            await store.close()
        log.info("alert_engine_stopped", **service.stats)
    return service


async def amain() -> None:
    settings = Settings()
    configure_logging("alert-engine")
    serve_metrics("alert-engine", enabled=settings.metrics_enabled)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    await serve(bootstrap=settings.kafka_bootstrap, dsn=settings.asyncpg_dsn, stop=stop)


def main() -> None:
    try:
        asyncio.run(amain())
    except KeyboardInterrupt:
        sys.exit(0)
