"""Entry point: `python -m harbor_processor`."""

from __future__ import annotations

import asyncio
import contextlib
import signal
import sys
from collections import Counter
from typing import Any

from aiokafka import AIOKafkaConsumer

from harbor_common.kafka import EventProducer
from harbor_common.log import bind_correlation_id, configure_logging, get_logger
from harbor_common.metrics import serve_metrics
from harbor_common.settings import Settings
from harbor_processor.retry import Interrupted, Retrier
from harbor_processor.service import Processor, Topics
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


async def serve(
    *,
    bootstrap: str,
    dsn: str,
    stop: asyncio.Event,
    topics: Topics | None = None,
    validate_contracts: bool = True,
    group_id: str = GROUP_ID,
    retrier: Retrier | None = None,
) -> Counter[str]:
    """Run the processor until `stop` is set; returns the final counters.

    Separate from `amain` so the integration tests can run the real thing (real consumer, real
    store, real producer) without touching process signals.
    """
    topics = topics or Topics()
    log = get_logger("harbor_processor")
    retrier = retrier or Retrier(stop)

    # Dependencies may still be starting (docker compose): wait for them instead of crashing.
    consumer: Any = AIOKafkaConsumer(
        topics.raw,
        bootstrap_servers=bootstrap,
        group_id=group_id,
        client_id="harbor-processor",
        enable_auto_commit=False,  # the offset is committed only after the database write
        auto_offset_reset="earliest",
    )
    producer = EventProducer(bootstrap, validate=validate_contracts, client_id="harbor-processor")
    store: Store | None = None
    stats: Counter[str] = Counter()
    try:
        try:
            store = await retrier.run(lambda: Store.connect(dsn))
            await store.maintain_partitions()  # before the first insert, not an hour later
            await retrier.run(producer.start)
            await retrier.run(consumer.start)
        except Interrupted:
            return stats
        log.info("processor_started", bootstrap=bootstrap, topic=topics.raw)

        processor = Processor(
            consumer=consumer,
            store=store,
            publisher=producer,
            stop=stop,
            retrier=retrier,
            topics=topics,
        )
        maintenance = asyncio.create_task(maintain_partitions(store, stop))
        try:
            await processor.run()
        finally:
            stats = processor.stats
            maintenance.cancel()
            with contextlib.suppress(asyncio.CancelledError):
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
    return stats


async def amain() -> int:
    settings = Settings()
    configure_logging("processor", settings.log_level)
    serve_metrics("processor", enabled=settings.metrics_enabled)
    bind_correlation_id()

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    await serve(
        bootstrap=settings.kafka_bootstrap,
        dsn=settings.asyncpg_dsn,
        stop=stop,
        validate_contracts=settings.validate_contracts,
    )
    return 0


def main() -> None:
    sys.exit(asyncio.run(amain()))
