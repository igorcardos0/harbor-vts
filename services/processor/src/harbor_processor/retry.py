"""Retry policy (tenacity) with the outage / transient distinction of `errors.py`."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

from tenacity import (
    AsyncRetrying,
    RetryCallState,
    retry_if_exception,
    wait_exponential_jitter,
)

from harbor_common.log import get_logger
from harbor_processor.errors import is_outage, is_transient

log = get_logger(__name__)
T = TypeVar("T")


class Interrupted(Exception):
    """Shutdown was requested while waiting for a dependency to come back.

    The batch is left uncommitted on purpose: after a restart Kafka redelivers it.
    """


class Retrier:
    """Exponential backoff 0.5 s -> 8 s with jitter. 5 attempts for transient errors, unlimited
    for outages (see `errors.py` for why)."""

    def __init__(
        self,
        stop: asyncio.Event,
        *,
        max_attempts: int = 5,
        initial: float = 0.5,
        cap: float = 8.0,
        jitter: float = 0.25,
    ) -> None:
        self._stop = stop
        self._max_attempts = max_attempts
        self._wait = wait_exponential_jitter(multiplier=initial, max=cap, jitter=jitter)

    def _give_up(self, state: RetryCallState) -> bool:
        if self._stop.is_set():
            return True
        outcome = state.outcome
        exc = outcome.exception() if outcome is not None else None
        if exc is not None and is_outage(exc):
            return False
        return state.attempt_number >= self._max_attempts

    async def _sleep(self, delay: float) -> None:
        """Sleep, but wake up immediately if shutdown is requested."""
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=delay)
        except TimeoutError:
            pass

    def _log(self, state: RetryCallState) -> None:
        outcome = state.outcome
        exc = outcome.exception() if outcome is not None else None
        log.warning(
            "retrying",
            attempt=state.attempt_number,
            kind="outage" if exc is not None and is_outage(exc) else "transient",
            error=repr(exc),
        )

    async def run(self, operation: Callable[[], Awaitable[T]]) -> T:
        retrying = AsyncRetrying(
            retry=retry_if_exception(is_transient),
            stop=self._give_up,
            wait=self._wait,
            sleep=self._sleep,
            before_sleep=self._log,
            reraise=True,
        )

        # tenacity awaits only functions declared with `async def`; a lambda that returns a
        # coroutine looks synchronous to it and the coroutine would never be awaited.
        async def attempt() -> T:
            return await operation()

        try:
            return await retrying(attempt)
        except Exception as exc:
            if self._stop.is_set() and is_outage(exc):
                raise Interrupted from exc
            raise
