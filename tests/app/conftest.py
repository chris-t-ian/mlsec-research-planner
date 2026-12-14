"""Restore global logging state after every app test.

``get_settings()`` (called by the planner-run tests) runs ``configure_logging``, which sets
the root level and may add a handler; that leaks into later tests (e.g. tests/sources log
assertions). The logic is in logging_state.py so a test can drive it by hand.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from logging_state import logging_guard


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    yield from logging_guard()
