"""Kafka producer for Harbor VTS events."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from typing import Any

from aiokafka import AIOKafkaProducer

from harbor_common.contracts import validate_event
from harbor_common.envelope import Envelope
from harbor_common.log import get_logger

log = get_logger(__name__)


class EventProducer:
    """Publishes envelopes keyed by MMSI.

    - Key = MMSI: Kafka only orders messages inside a partition, and the same key always
      lands in the same partition, so each vessel's messages stay in order.
    - `acks=all` + idempotent producer: a broker-side retry cannot duplicate a record.
    - `publish()` only waits for the record to be queued (so a producer can batch and reach
      thousands of msgs/s) and returns the delivery future. Failures are counted and logged
      by a callback, never swallowed.
    """

    def __init__(
        self,
        bootstrap: str,
        *,
        validate: bool = True,
        client_id: str = "harbor-producer",
        producer: Any | None = None,
    ) -> None:
        self._validate = validate
        # `producer` lets tests inject a fake; production code always builds the real one.
        self._producer: Any = producer or AIOKafkaProducer(
            bootstrap_servers=bootstrap,
            client_id=client_id,
            acks="all",
            enable_idempotence=True,
            linger_ms=20,
        )
        self.delivered = 0
        self.failed = 0

    async def start(self) -> None:
        await self._producer.start()

    async def stop(self) -> None:
        # stop() flushes whatever is still queued.
        await self._producer.stop()

    async def flush(self) -> None:
        await self._producer.flush()

    async def publish(
        self, topic: str, envelope: Envelope, *, key: str | None = None
    ) -> asyncio.Future[Any]:
        """`key` overrides the partition key (default: the MMSI); alert.v1 is keyed by dedup_key."""
        data = envelope.to_dict()
        if self._validate:
            validate_event(data)
        value = json.dumps(data, separators=(",", ":"), allow_nan=False).encode("utf-8")
        future: asyncio.Future[Any] = await self._producer.send(
            topic,
            value=value,
            key=(key if key is not None else str(envelope.mmsi)).encode("ascii"),
            headers=[
                ("event_id", envelope.event_id.encode("ascii")),
                ("event_type", envelope.event_type.encode("ascii")),
                ("schema_version", str(envelope.schema_version).encode("ascii")),
            ],
        )
        future.add_done_callback(self._on_delivery)
        return future

    async def publish_raw(
        self,
        topic: str,
        *,
        key: bytes | None,
        value: bytes | None,
        headers: Sequence[tuple[str, bytes]] = (),
    ) -> asyncio.Future[Any]:
        """Send bytes exactly as given, with no validation and no envelope.

        For the dead-letter topic: the record is there precisely because it is not a valid
        event, so it cannot be built as (or checked against) an `Envelope`.
        """
        future: asyncio.Future[Any] = await self._producer.send(
            topic, value=value, key=key, headers=list(headers)
        )
        future.add_done_callback(self._on_delivery)
        return future

    def _on_delivery(self, future: asyncio.Future[Any]) -> None:
        if future.cancelled():
            return
        error = future.exception()
        if error is None:
            self.delivered += 1
        else:
            self.failed += 1
            log.error("kafka_delivery_failed", error=repr(error))
