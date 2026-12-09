"""Test-wide fixtures."""

from __future__ import annotations

import logging
from collections.abc import Iterator

import pytest
import structlog


@pytest.fixture(autouse=True)
def _isolate_logging() -> Iterator[None]:
    """Undo `configure_logging()` after every test.

    It binds structlog to the current `sys.stdout`. Under pytest that is a per-test capture
    file, which is closed when the test ends: without this reset, any later test that logs
    would write to a closed file.
    """
    yield
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()
    root = logging.getLogger()
    root.handlers[:] = []
    root.setLevel(logging.WARNING)
