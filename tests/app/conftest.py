"""Restore global logging state after every app test.

``get_settings()`` (called by the planner-run tests) runs ``configure_logging``, which sets
the root level and may add a handler; that leaks into later tests (e.g. tests/sources log
assertions). Root and named logger levels and the root handlers are put back.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    root = logging.getLogger()
    level, handlers = root.level, list(root.handlers)
    named = {
        n: lg.level
        for n, lg in logging.root.manager.loggerDict.items()
        if isinstance(lg, logging.Logger)
    }
    yield
    root.setLevel(level)
    for h in list(root.handlers):
        if h not in handlers:
            root.removeHandler(h)
    for h in handlers:
        if h not in root.handlers:
            root.addHandler(h)
    for n, lg in list(logging.root.manager.loggerDict.items()):
        if isinstance(lg, logging.Logger):
            lg.setLevel(named.get(n, logging.NOTSET))
