"""Entry point: `python -m harbor_processor`."""

from __future__ import annotations

import asyncio
import contextlib
import signal
import sys
from typing import Any

from aiokafka import AIOKafkaConsumer

from harbor_common.kafka import EventProducer
from harbor_common.log import bind_correlation_id, configure_logging, get_logger
from harbor_common.settings import Settings
from harbor_processor.retry import Interrupted, Retrier
from harbor_processor.service import TOPIC_RAW, Processor
from harbor_processor.store import Store

GROUP_ID = "processor"
MAINTENANCE_EVERY_S = 3600.0


async def maintain_partitions(store: Store, stop: asyncio.Event) -> None:
    """Keep tomorrow's partitions created and drop the expired ones, once an hour.

    A failure here must not stop ingestion: the next run tries again, and the window created
    ahead of time (3 days) gives plenty of margin.
    """
    log = get_logger("harbor_processor.partitions")
    while not stop.is_set():
        try:
            await store.maintain_partitions()
        except Exception as exc:
            log.error("partition_maintenance_failed", error=repr(exc))
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=MAINTENANCE_EVERY_S)


async def amain() -> int:
    settings = Settings()
    configure_logging("processor", settings.log_level)
    log = get_logger("harbor_processor")
    bind_correlation_id()

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    retrier = Retrier(stop)

    # Dependencies may still be starting (docker compose): wait for them instead of crashing.
    consumer: Any = AIOKafkaConsumer(
        TOPIC_RAW,
        bootstrap_servers=settings.kafka_bootstrap,
        group_id=GROUP_ID,
        client_id="harbor-processor",
        enable_auto_commit=False,  # the offset is committed only after the database write
        auto_offset_reset="earliest",
    )
    producer = EventProducer(
        settings.kafka_bootstrap, validate=settings.validate_contracts, client_id="harbor-processor"
    )
    store: Store | None = None
    try:
        try:
            store = await retrier.run(lambda: Store.connect(settings.asyncpg_dsn))
            await store.maintain_partitions()  # before the first insert, not an hour later
            await retrier.run(producer.start)
            await retrier.run(consumer.start)
        except Interrupted:
            return 0
        log.info("processor_started", bootstrap=settings.kafka_bootstrap, topic=TOPIC_RAW)

        processor = Processor(consumer=consumer, store=store, publisher=producer, stop=stop)
        maintenance = asyncio.create_task(maintain_partitions(store, stop))
        try:
            await processor.run()
        finally:
            stop.set()
            await maintenance
            log.info("processor_stopped", **processor.stats)
    finally:
        # No commit here on purpose: whatever was not committed is redelivered and is idempotent.
        with contextlib.suppress(Exception):
            await consumer.stop()
        with contextlib.suppress(Exception):
            await producer.stop()
        if store is not None:
            await store.close()
    return 0


def main() -> None:
    sys.exit(asyncio.run(amain()))
