"""Which errors are worth retrying, and which ones never will succeed.

Three classes, three behaviours:

- **outage**: the database or Kafka is unreachable. Nothing is wrong with the message, so it must
  not be thrown away: wait (capped backoff) and retry for as long as it takes, without advancing
  the offset. When the dependency returns, processing resumes with nothing lost.
- **transient**: a one-off problem such as a deadlock or a serialization failure. A few retries
  usually fix it; if they do not, the message goes to the DLQ so it cannot block the partition.
- **permanent**: the message itself is wrong (bad payload, no partition for its date). Retrying
  cannot help; straight to the DLQ.
"""

from __future__ import annotations

import asyncpg
from aiokafka.errors import KafkaError

# PostgreSQL SQLSTATE codes: https://www.postgresql.org/docs/16/errcodes-appendix.html
_TRANSIENT_SQLSTATES = {
    "40001",  # serialization_failure
    "40P01",  # deadlock_detected
    "55P03",  # lock_not_available
    "57014",  # query_canceled (statement timeout)
}
_TRANSIENT_CLASSES = ("53",)  # insufficient resources (disk full, out of memory, too many conns)


def is_outage(exc: BaseException) -> bool:
    """A dependency is unreachable. `TimeoutError` is an `OSError`, so a hung query counts too."""
    if isinstance(exc, OSError | asyncpg.PostgresConnectionError | asyncpg.InterfaceError):
        return True
    if isinstance(exc, asyncpg.CannotConnectNowError):  # server is starting up or shutting down
        return True
    return isinstance(exc, KafkaError)


def is_transient(exc: BaseException) -> bool:
    if is_outage(exc):
        return True
    if isinstance(exc, asyncpg.PostgresError):
        code = exc.sqlstate or ""
        return code in _TRANSIENT_SQLSTATES or code.startswith(_TRANSIENT_CLASSES)
    return False


def is_permanent_db_error(exc: BaseException) -> bool:
    """PostgreSQL rejected the data itself (constraint, type, missing partition...)."""
    return isinstance(exc, asyncpg.PostgresError) and not is_transient(exc)
