"""Daily partitions of `positions`: create the coming ones, drop the expired ones.

Why partition by day: retention becomes `DROP TABLE` of a whole partition, which is instant and
leaves no dead rows to vacuum. A `DELETE` of a day of history would rewrite millions of rows.
Why by hand instead of `pg_partman`: the mechanism is small enough to read and to explain.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from harbor_common.log import get_logger

log = get_logger(__name__)

PARENT = "positions"
_NAME = re.compile(rf"^{PARENT}_(\d{{8}})$")
# Two processors starting together must not race on CREATE/DROP: one waits for the other.
_LOCK_KEY = 7_201_201


def partition_name(day: date) -> str:
    return f"{PARENT}_{day:%Y%m%d}"


def day_of(name: str) -> date | None:
    """The day a partition holds, or None if the table is not one of ours."""
    match = _NAME.match(name)
    if match is None:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y%m%d").date()
    except ValueError:
        return None


def _bounds(day: date) -> tuple[str, str]:
    start = datetime(day.year, day.month, day.day, tzinfo=UTC)
    return start.isoformat(), (start + timedelta(days=1)).isoformat()


async def ensure_partitions(
    conn: Any, today: date, *, behind: int = 1, ahead: int = 3
) -> list[str]:
    """Create the partitions for `today - behind .. today + ahead` (UTC days). Returns new names.

    `behind` absorbs messages that arrive a little after midnight carrying yesterday's time.
    Names come from `date` formatting only, so building the SQL by string is safe.
    """
    created: list[str] = []
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock($1)", _LOCK_KEY)
        existing = {row["relname"] for row in await _children(conn)}
        for offset in range(-behind, ahead + 1):
            day = today + timedelta(days=offset)
            name = partition_name(day)
            if name in existing:
                continue
            start, end = _bounds(day)
            await conn.execute(
                f"CREATE TABLE {name} PARTITION OF {PARENT} "
                f"FOR VALUES FROM ('{start}') TO ('{end}')"
            )
            created.append(name)
    if created:
        log.info("partitions_created", partitions=created)
    return created


async def drop_expired(conn: Any, today: date, *, keep_days: int = 7) -> list[str]:
    """Drop partitions older than `keep_days` days. Returns the dropped names."""
    cutoff = today - timedelta(days=keep_days)
    dropped: list[str] = []
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock($1)", _LOCK_KEY)
        for row in await _children(conn):
            day = day_of(row["relname"])
            if day is not None and day < cutoff:
                await conn.execute(f"DROP TABLE {row['relname']}")
                dropped.append(row["relname"])
    if dropped:
        log.info("partitions_dropped", partitions=dropped)
    return dropped


async def _children(conn: Any) -> list[Any]:
    return list(
        await conn.fetch(
            "SELECT c.relname FROM pg_inherits i "
            "JOIN pg_class c ON c.oid = i.inhrelid "
            "WHERE i.inhparent = $1::regclass ORDER BY c.relname",
            PARENT,
        )
    )
