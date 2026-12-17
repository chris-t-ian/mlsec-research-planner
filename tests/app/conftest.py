"""Restore global logging state after every app test.

``get_settings()`` (called by the planner-run tests) runs ``configure_logging``, which sets
the root level and may add a handler; that leaks into later tests (e.g. tests/sources log
assertions). The logic is in logging_state.py so a test can drive it by hand.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

# chainlit's __init__ runs load_dotenv(cwd/CHAINLIT_ENV_FILE) on first import, which would put
# .env values into os.environ for the whole session. Point it at a file that does not exist
# (read once, at the first import, so this must run before any test imports chainlit).
os.environ["CHAINLIT_ENV_FILE"] = "no-such-env-file-for-tests"

import pytest
from logging_state import logging_guard


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    yield from logging_guard()


@pytest.fixture(autouse=True)
def env_guard() -> Iterator[None]:
    """Fail (and restore) when a test leaves new environment variables behind."""
    before = dict(os.environ)
    yield
    added = sorted(set(os.environ) - set(before))
    os.environ.clear()
    os.environ.update(before)
    assert not added, f"test left new environment variables: {added}"


@pytest.fixture(autouse=True)
def no_panel_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests that build a PanelController without an explicit ``min_gap_s`` must not wait the
    real minimum gap between updates (the gap itself is tested with a fake clock)."""
    import panel_render

    monkeypatch.setattr(panel_render, "PANEL_MIN_GAP_S", 0.0)


@pytest.fixture(autouse=True)
def no_card_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Same for the progress cards: no real wait between updates (the gap itself is tested with
    a fake clock)."""
    import progress_cards

    monkeypatch.setattr(progress_cards, "CARD_MIN_GAP_S", 0.0)
