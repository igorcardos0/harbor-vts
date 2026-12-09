"""Entry point: `python -m harbor_ingestor`."""

from __future__ import annotations

import asyncio
import signal
import sys
from datetime import UTC, datetime

from harbor_common.kafka import EventProducer
from harbor_common.log import bind_correlation_id, configure_logging, get_logger
from harbor_common.metrics import register_counters, serve_metrics
from harbor_common.settings import Settings
from harbor_ingestor.aisstream import AisStreamClient
from harbor_ingestor.digitraffic import DigitrafficClient
from harbor_ingestor.pipeline import report_stats, run_live, run_simulator
from harbor_ingestor.simulator import Simulator


async def amain() -> int:
    settings = Settings()
    configure_logging("ingestor", settings.log_level)
    log = get_logger("harbor_ingestor")
    bind_correlation_id()

    if settings.ais_source == "aisstream" and not settings.aisstream_api_key.get_secret_value():
        log.error("aisstream_api_key_missing", hint="set AISSTREAM_API_KEY in .env")
        return 2

    producer = EventProducer(
        settings.kafka_bootstrap,
        validate=settings.validate_contracts,
        client_id="harbor-ingestor",
    )
    try:
        await producer.start()
    except Exception as exc:  # aiokafka raises several connection error types
        log.error("kafka_unavailable", bootstrap=settings.kafka_bootstrap, error=repr(exc))
        return 1

    serve_metrics("ingestor", enabled=settings.metrics_enabled)
    register_counters(
        "harbor_ingestor_messages",
        "AIS messages published to Kafka, by outcome.",
        lambda: {"delivered": producer.delivered, "failed": producer.failed},
        label="outcome",
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    log.info(
        "ingestor_started",
        bootstrap=settings.kafka_bootstrap,
        source=settings.ais_source,
        bbox=settings.bbox,
    )
    if settings.ais_source == "aisstream":
        pump_task = run_live(
            AisStreamClient(api_key=settings.aisstream_api_key, bbox=settings.bbox, stop=stop),
            producer,
            "aisstream",
        )
    elif settings.ais_source == "digitraffic":
        pump_task = run_live(
            DigitrafficClient(bbox=settings.bbox, stop=stop), producer, "digitraffic"
        )
    else:
        simulator = Simulator(
            seed=settings.sim_seed,
            vessels=settings.sim_vessels,
            start=settings.virtual_start(datetime.now(UTC)),
        )
        pump_task = run_simulator(simulator, producer, stop, speed=settings.sim_speed)
    try:
        await asyncio.gather(pump_task, report_stats(producer, stop))
    finally:
        await producer.stop()  # flushes what is still queued
        log.info("ingestor_stopped", delivered=producer.delivered, failed=producer.failed)
    return 0


def main() -> None:
    sys.exit(asyncio.run(amain()))
