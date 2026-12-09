"""Re-publish dead-lettered messages to their original topic.

Safe to run more than once: the processor is idempotent, so a message that was meanwhile fixed
(a partition created, a bug patched) is processed once, and one that still fails simply returns
to the DLQ with a new set of headers.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import Counter
from collections.abc import Sequence
from typing import Any

from aiokafka import AIOKafkaConsumer, TopicPartition
from aiokafka.admin import AIOKafkaAdminClient

from harbor_common.kafka import EventProducer
from harbor_common.log import configure_logging, get_logger
from harbor_common.settings import Settings
from harbor_processor.service import Topics

log = get_logger(__name__)


def _headers(record: Any) -> dict[str, str]:
    return {key: (value or b"").decode("utf-8", "replace") for key, value in record.headers}


async def partitions_of(bootstrap: str, topic: str) -> list[TopicPartition]:
    """The partitions of a topic, asked to the broker (admin API).

    `consumer.partitions_for_topic()` answers from a metadata cache that stays empty for a topic
    the consumer never subscribed to, which looks exactly like "the DLQ is empty".
    """
    admin = AIOKafkaAdminClient(bootstrap_servers=bootstrap)
    await admin.start()
    try:
        (description,) = await admin.describe_topics([topic])
    finally:
        await admin.close()
    return [TopicPartition(topic, int(p["partition"])) for p in description["partitions"]]


async def _caught_up(consumer: Any, partitions: list[TopicPartition], end: dict[Any, int]) -> bool:
    """True once every partition has been read up to the end offset taken at the start."""
    for tp in partitions:
        if await consumer.position(tp) < end[tp]:
            return False
    return True


async def reprocess(
    bootstrap: str,
    *,
    error_type: str | None = None,
    dry_run: bool = False,
    topics: Topics | None = None,
) -> Counter[str]:
    """Replay what is in the DLQ *now* (a snapshot: messages added meanwhile are not chased)."""
    topics = topics or Topics()
    counts: Counter[str] = Counter()
    consumer: Any = AIOKafkaConsumer(
        bootstrap_servers=bootstrap, group_id=None, enable_auto_commit=False
    )
    producer = EventProducer(bootstrap, validate=False, client_id="harbor-reprocess-dlq")
    await consumer.start()
    await producer.start()
    try:
        partitions = await partitions_of(bootstrap, topics.dlq)
        if not partitions:
            return counts
        consumer.assign(partitions)
        await consumer.seek_to_beginning(*partitions)
        end = await consumer.end_offsets(partitions)

        futures = []
        while not await _caught_up(consumer, partitions, end):
            for batch in (await consumer.getmany(timeout_ms=1000, max_records=500)).values():
                for record in batch:
                    counts["seen"] += 1
                    headers = _headers(record)
                    if error_type is not None and headers.get("error_type") != error_type:
                        counts["skipped"] += 1
                        continue
                    if dry_run:
                        counts["would_republish"] += 1
                        continue
                    target = headers.get("original_topic", topics.raw)
                    futures.append(
                        await producer.publish_raw(target, key=record.key, value=record.value)
                    )
                    counts["republished"] += 1
        await asyncio.gather(*futures)
    finally:
        await consumer.stop()
        await producer.stop()
    return counts


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Re-publish dead-lettered messages.")
    parser.add_argument("--error-type", help="only messages with this error_type header")
    parser.add_argument("--dry-run", action="store_true", help="count, but publish nothing")
    args = parser.parse_args(argv)

    settings = Settings()
    configure_logging("reprocess-dlq", settings.log_level)
    counts = asyncio.run(
        reprocess(settings.kafka_bootstrap, error_type=args.error_type, dry_run=args.dry_run)
    )
    log.info("reprocess_done", **counts)
    sys.exit(0)
