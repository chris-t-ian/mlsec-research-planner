"""Snapshot/restore of global logging state (used by the autouse fixture in conftest.py)."""

from __future__ import annotations

import logging
from collections.abc import Iterator


def logging_guard() -> Iterator[None]:
    """Generator: snapshot on the first next(), restore root and named loggers on the second."""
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
