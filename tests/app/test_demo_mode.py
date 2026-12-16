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
        llm=SimpleNamespace(replay_mode=mode),
        sources=SimpleNamespace(demo_mode=sources),
        limits=SimpleNamespace(max_question_chars=2000),
        security=SimpleNamespace(max_token_chars=200),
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

    monkeypatch.setattr(chat, "open_run_store", lambda s: object())  # no store file offline
    monkeypatch.setattr(chat, "run_planner", boom)
    monkeypatch.setattr(chat, "ProgressSink", lambda *_a, **_k: Sink())
    monkeypatch.setattr(chat, "ChainlitLayer", lambda: None)
    monkeypatch.setattr(chat.cl, "run_sync", None, raising=False)
    asyncio.new_event_loop().run_until_complete(chat.handle_idea("idea"))
    assert FakeMessage.sent[0] == demo_mode.BADGE_REPLAY  # run header
    assert FakeMessage.sent[-1] == demo_mode.REPLAY_MISS_LINE
    assert "not recorded for demo mode" in FakeMessage.sent[-1]
    assert "Traceback" not in FakeMessage.sent[-1]


# ---------------------------------------------------------------- replay-miss run end


def state_of(status: Any, report: Any = None) -> dict[str, Any]:
    return {"status": status, "report": report, "llm_calls": []}


def test_failed_with_miss_shows_miss_line_not_generic() -> None:
    from run_end import STATUS_LINES, run_end_markdown

    from mlsec_planner.contracts import RunStatus

    out = run_end_markdown(state_of(RunStatus.FAILED), False, True)  # type: ignore[arg-type]
    assert demo_mode.REPLAY_MISS_LINE in out
    assert STATUS_LINES[RunStatus.FAILED] not in out


def test_failed_with_llm_error_shows_generic_line() -> None:
    from run_end import STATUS_LINES, run_end_markdown

    from mlsec_planner.contracts import RunStatus

    out = run_end_markdown(state_of(RunStatus.FAILED), False, False)  # type: ignore[arg-type]
    assert STATUS_LINES[RunStatus.FAILED] in out
    assert demo_mode.REPLAY_MISS_LINE not in out


def test_finished_with_worker_miss_adds_one_line() -> None:
    from run_end import STATUS_LINES, run_end_markdown

    from mlsec_planner.contracts import RunStatus

    s = state_of(RunStatus.COMPLETED)
    out = run_end_markdown(s, False, True)  # type: ignore[arg-type]
    assert out == "\n\n".join([STATUS_LINES[RunStatus.COMPLETED], demo_mode.WORKER_MISS_LINE])
    assert "fewer sources" in out


def test_no_miss_output_is_unchanged() -> None:
    from run_end import STATUS_LINES, run_end_markdown

    from mlsec_planner.contracts import RunStatus

    s = state_of(RunStatus.COMPLETED)
    assert run_end_markdown(s) == STATUS_LINES[RunStatus.COMPLETED]  # type: ignore[arg-type]
    assert run_end_markdown(s, False, False) == STATUS_LINES[RunStatus.COMPLETED]  # type: ignore[arg-type]


def test_sink_records_miss_per_run_and_marks_step() -> None:
    from test_progress_render import run_inline, sink_and_layer

    from mlsec_planner.events import (
        FAILURE_KEY,
        FAILURE_LLM_ERROR,
        FAILURE_REPLAY_MISS,
    )

    a, la = sink_and_layer()
    b, _lb = sink_and_layer()
    c, _lc = sink_and_layer()
    a.step_started("judge", "x", None)
    a.step_finished("judge", None, {FAILURE_KEY: FAILURE_REPLAY_MISS})
    b.step_finished("judge", None, {FAILURE_KEY: FAILURE_LLM_ERROR})
    assert a.replay_miss_seen and not b.replay_miss_seen and not c.replay_miss_seen
    close = next(e for e in la.log if e[0] == "close")
    assert demo_mode.STEP_MISS_LINE in close[2]
    run_inline(a.close_all())


def header_chat(monkeypatch: pytest.MonkeyPatch, mode: str) -> Any:
    chat = chat_module(monkeypatch, mode, True)

    class Sink:
        replay_miss_seen = False

        async def suspend(self) -> None: ...
        async def close_all(self) -> None: ...

    async def done(*_a: Any, **_k: Any) -> Any:
        return {"status": "completed", "llm_calls": []}

    monkeypatch.setattr(chat, "run_planner", done)
    monkeypatch.setattr(chat, "ProgressSink", lambda *_a, **_k: Sink())
    monkeypatch.setattr(chat, "ChainlitLayer", lambda: None)
    monkeypatch.setattr(chat.cl, "run_sync", None, raising=False)
    return chat


def test_handle_idea_header_off_has_none(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = header_chat(monkeypatch, "off")
    asyncio.new_event_loop().run_until_complete(chat.handle_idea("idea"))
    assert demo_mode.BADGE_REPLAY not in FakeMessage.sent
    assert demo_mode.BADGE_RECORD not in FakeMessage.sent
    assert len(FakeMessage.sent) == 1  # run end only


def test_handle_idea_header_record(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = header_chat(monkeypatch, "record")
    asyncio.new_event_loop().run_until_complete(chat.handle_idea("idea"))
    assert FakeMessage.sent[0] == demo_mode.BADGE_RECORD
