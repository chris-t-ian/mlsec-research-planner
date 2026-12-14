"""Demo-mode badge, mismatch warning and replay-miss line (offline)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, ClassVar

import demo_mode
import pytest

from mlsec_planner.agent.planner.llm_client import GuardedReplayMissError
from mlsec_planner.llm import ReplayMissError


def test_badge_per_mode() -> None:
    assert "Recorded demo run" in str(demo_mode.badge("replay"))
    assert "no live model calls" in demo_mode.BADGE_REPLAY
    assert "being recorded" in str(demo_mode.badge("record"))
    assert demo_mode.badge("off") is None


@pytest.mark.parametrize(
    ("mode", "sources", "expected"),
    [
        ("replay", False, demo_mode.MISMATCH_REPLAY_LIVE_SOURCES),
        ("record", True, demo_mode.MISMATCH_RECORD_CACHED_SOURCES),
        ("replay", True, None),
        ("record", False, None),
        ("off", True, None),
        ("off", False, None),
    ],
)
def test_mismatch_warning(mode: str, sources: bool, expected: str | None) -> None:
    assert demo_mode.mismatch_warning(mode, sources) == expected


def test_off_shows_nothing() -> None:
    assert demo_mode.welcome_lines("off", False) == []


class FakeMessage:
    sent: ClassVar[list[str]] = []

    def __init__(self, content: str = "") -> None:
        self.content = content

    async def send(self) -> None:
        FakeMessage.sent.append(self.content)


def chat_module(monkeypatch: pytest.MonkeyPatch, mode: str, sources: bool) -> Any:
    import planner_chat

    FakeMessage.sent = []
    monkeypatch.setattr(planner_chat.cl, "Message", FakeMessage)
    settings = SimpleNamespace(
        llm=SimpleNamespace(replay_mode=mode), sources=SimpleNamespace(demo_mode=sources)
    )
    monkeypatch.setattr(planner_chat, "get_settings", lambda: settings)
    return planner_chat


def test_welcome_replay_with_live_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = chat_module(monkeypatch, "replay", False)
    asyncio.new_event_loop().run_until_complete(chat.welcome())
    assert len(FakeMessage.sent) == 2
    assert FakeMessage.sent[0] == chat.WELCOME
    assert demo_mode.BADGE_REPLAY in FakeMessage.sent[1]
    assert demo_mode.MISMATCH_REPLAY_LIVE_SOURCES in FakeMessage.sent[1]


def test_welcome_off_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = chat_module(monkeypatch, "off", False)
    asyncio.new_event_loop().run_until_complete(chat.welcome())
    assert FakeMessage.sent == [chat.WELCOME]


@pytest.mark.parametrize("exc", [ReplayMissError(), GuardedReplayMissError("x", [])])
def test_replay_miss_reaching_app(monkeypatch: pytest.MonkeyPatch, exc: Exception) -> None:
    chat = chat_module(monkeypatch, "replay", True)

    async def boom(*_a: Any, **_k: Any) -> Any:
        raise exc

    class Sink:
        async def suspend(self) -> None: ...
        async def close_all(self) -> None: ...

    monkeypatch.setattr(chat, "run_planner", boom)
    monkeypatch.setattr(chat, "ProgressSink", lambda *_a, **_k: Sink())
    monkeypatch.setattr(chat, "ChainlitLayer", lambda: None)
    monkeypatch.setattr(chat.cl, "run_sync", None, raising=False)
    asyncio.new_event_loop().run_until_complete(chat.handle_idea("idea"))
    assert FakeMessage.sent[0] == demo_mode.BADGE_REPLAY  # run header
    assert FakeMessage.sent[-1] == demo_mode.REPLAY_MISS_LINE
    assert "not recorded for demo mode" in FakeMessage.sent[-1]
    assert "Traceback" not in FakeMessage.sent[-1]
