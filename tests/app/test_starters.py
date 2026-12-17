"""Demo starters: two fixed ideas in replay mode only, byte-identical, same on_message path."""

from __future__ import annotations

import importlib
import sys
from types import SimpleNamespace
from typing import Any

import pytest
from test_main_routing import patch_session

from mlsec_planner import startup


@pytest.fixture
def main_module(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(startup, "run_checks", lambda target="app", settings=None: [])
    monkeypatch.delitem(sys.modules, "main", raising=False)
    module = importlib.import_module("main")
    yield module
    sys.modules.pop("main", None)


# Chris-owned strings; the replay keys depend on them. Written out here on purpose.
DEV_01 = (
    "Does a local likelihood-ratio membership inference attack beat distance-to-closest-record "
    "(DCR) attacks on synthetic tabular data from TVAE trained on Adult?"
)
DEV_03 = (
    "Can fluency-constrained adversarial suffixes suppress an SAE feature used as a safety "
    "monitor while keeping the model's output unchanged?"
)


def test_replay_mode_gives_exactly_the_two_ideas_in_order() -> None:
    from starters import starters_for

    got = starters_for("replay")
    assert [s.message for s in got] == [DEV_01, DEV_03]
    assert all(s.label and "novel" not in s.label.lower() for s in got)
    assert len({s.label for s in got}) == 2


@pytest.mark.parametrize("mode", ["off", "record", "", "Replay"])
def test_no_starters_outside_replay_mode(mode: str) -> None:
    from starters import starters_for

    assert starters_for(mode) == []


async def test_set_starters_follows_the_setting_and_has_no_icon(
    main_module: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for mode, n in (("replay", 2), ("off", 0), ("record", 0)):
        settings = SimpleNamespace(llm=SimpleNamespace(replay_mode=mode))
        monkeypatch.setattr(main_module, "get_settings", lambda s=settings: s)
        got = await main_module.set_starters(None)
        assert len(got) == n
        assert all(s.icon is None and s.command is None for s in got)
        if n:
            assert [s.message for s in got] == [DEV_01, DEV_03]


async def test_set_starters_without_a_configuration_gives_none(
    main_module: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mlsec_planner.config import ConfigError

    def broken() -> Any:
        raise ConfigError("x")

    monkeypatch.setattr(main_module, "get_settings", broken)
    assert await main_module.set_starters(None) == []


@pytest.mark.parametrize("idea", [DEV_01, DEV_03])
async def test_a_starter_message_reaches_core_through_on_message_unchanged(
    main_module: Any,
    monkeypatch: pytest.MonkeyPatch,
    idea: str,
) -> None:
    handled = patch_session(monkeypatch, main_module, allowed=True)
    settings = SimpleNamespace(llm=SimpleNamespace(replay_mode="replay"))
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    starter = next(s for s in await main_module.set_starters(None) if s.message == idea)
    # Chainlit sends the starter message as an ordinary user message
    await main_module.on_message(SimpleNamespace(content=starter.message))
    assert handled == [idea]  # handle_idea gets the exact string


@pytest.mark.parametrize("idea", [DEV_01, DEV_03])
def test_the_idea_check_leaves_the_starter_text_unchanged(idea: str) -> None:
    from idea_check import check_idea

    from mlsec_planner.config import get_settings

    result = check_idea(idea, get_settings())
    assert result.ok and result.text == idea
