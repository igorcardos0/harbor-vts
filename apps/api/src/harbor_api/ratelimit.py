"""A small in-memory limiter, enough to slow down password guessing on one API instance."""

from __future__ import annotations

import time
from collections import defaultdict, deque


class RateLimiter:
    """At most `limit` hits per `window` seconds for each key (here: the client IP)."""

    def __init__(self, limit: int, window: float) -> None:
        self._limit = limit
        self._window = window
        self._hits: defaultdict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, now: float | None = None) -> float:
        """Register a hit. Returns 0 if allowed, otherwise the seconds until it would be."""
        moment = time.monotonic() if now is None else now
        hits = self._hits[key]
        while hits and moment - hits[0] >= self._window:
            hits.popleft()
        if len(hits) >= self._limit:
            return self._window - (moment - hits[0])
        hits.append(moment)
        if not hits:  # pragma: no cover
            del self._hits[key]
        return 0.0
