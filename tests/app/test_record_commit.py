"""Record-mode staging: commit only when the run completed (fakes, no store on disk)."""

from __future__ import annotations

import asyncio
import sqlite3
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

from mlsec_planner.contracts import RunStatus
from mlsec_planner.llm_replay import ReplayStoreError


class FakeMessage:
    sent: ClassVar[list[str]] = []

    def __init__(self, content: str = "", **_k: Any) -> None:
        self.content = content

    async def send(self) -> None:
        FakeMessage.sent.append(self.content)


class FakeSink:
    replay_miss_seen = False

    async def suspend(self) -> None: ...
    async def close_all(self) -> None: ...


def setup(
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    run: Any,
    commit_error: bool | Exception = False,
) -> Any:
    import planner_chat as chat

    FakeMessage.sent = []
    staged = object()
    calls: list[tuple[object, bool]] = []

    def fake_commit(store: Any, *, completed: bool) -> int:
        calls.append((store, completed))
        if commit_error and completed:
            raise (
                commit_error
                if isinstance(commit_error, Exception)
                else ReplayStoreError("locked: secret-content")
            )
        return 0

    settings = SimpleNamespace(
        llm=SimpleNamespace(replay_mode=mode),
        sources=SimpleNamespace(demo_mode=True),
        limits=SimpleNamespace(max_question_chars=2000),
        security=SimpleNamespace(max_token_chars=200),
    )
    monkeypatch.setattr(chat.cl, "Message", FakeMessage)
    monkeypatch.setattr(chat.cl, "run_sync", None, raising=False)
    monkeypatch.setattr(chat, "get_settings", lambda: settings)
    store = {"record": staged, "replay": object(), "off": None}[mode]
    opened: list[object | None] = []
    monkeypatch.setattr(chat, "open_run_store", lambda s: opened.append(store) or store)
    chat.opened = opened  # type: ignore[attr-defined]
    monkeypatch.setattr(chat, "commit_staged", fake_commit)
    monkeypatch.setattr(chat, "run_planner", run)
    monkeypatch.setattr(chat, "ProgressSink", lambda *_a, **_k: FakeSink())
    monkeypatch.setattr(chat, "ChainlitLayer", lambda: None)

    async def sync_offload(fn: Any, *args: Any) -> Any:
        return fn(*args)

    monkeypatch.setattr(chat, "offload", sync_offload)
    monkeypatch.setattr(chat, "run_end_markdown", lambda *_a: "REPORT")
    chat.calls = calls  # type: ignore[attr-defined]
    chat.staged = staged  # type: ignore[attr-defined]
    return chat


def run_with(status: RunStatus | BaseException) -> Any:
    async def run(*_a: Any, **_k: Any) -> Any:
        if isinstance(status, BaseException):
            raise status
        return {"status": status}

    return run


def go(chat: Any) -> None:
    asyncio.new_event_loop().run_until_complete(chat.handle_idea("idea"))


def test_completed_is_committed(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = setup(monkeypatch, "record", run_with(RunStatus.COMPLETED))
    go(chat)
    assert chat.calls == [(chat.staged, True)]


@pytest.mark.parametrize(
    "outcome",
    [
        RunStatus.FAILED,
        RunStatus.STOPPED_BY_USER,
        RunStatus.BUDGET_EXHAUSTED,
        RuntimeError("boom"),
    ],
)
def test_not_completed_is_discarded(monkeypatch: pytest.MonkeyPatch, outcome: Any) -> None:
    chat = setup(monkeypatch, "record", run_with(outcome))
    go(chat)
    assert chat.calls == [(chat.staged, False)]


def test_cancelled_session_is_discarded(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = setup(monkeypatch, "record", run_with(asyncio.CancelledError()))
    with pytest.raises(asyncio.CancelledError):
        go(chat)
    assert chat.calls == [(chat.staged, False)]


def test_replay_miss_is_discarded(monkeypatch: pytest.MonkeyPatch) -> None:
    from mlsec_planner.llm import ReplayMissError

    chat = setup(monkeypatch, "record", run_with(ReplayMissError()))
    go(chat)
    assert chat.calls == [(chat.staged, False)]


def test_commit_error_is_friendly_and_report_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = setup(monkeypatch, "record", run_with(RunStatus.COMPLETED), commit_error=True)
    go(chat)
    assert FakeMessage.sent[-2:] == ["REPORT", chat.RECORD_COMMIT_ERROR]
    assert "secret-content" not in "".join(FakeMessage.sent)
    assert "Traceback" not in chat.RECORD_COMMIT_ERROR


@pytest.mark.parametrize("mode", ["off", "replay"])
def test_other_modes_do_not_stage(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    chat = setup(monkeypatch, mode, run_with(RunStatus.COMPLETED))
    go(chat)
    assert chat.calls == []
    assert "REPORT" in FakeMessage.sent[-1]


def test_wiring_gets_the_staged_store(monkeypatch: pytest.MonkeyPatch) -> None:
    import planner_chat as chat

    seen: dict[str, Any] = {}
    monkeypatch.setattr(chat.RetrievalDeps, "from_settings", lambda s: "ret")
    monkeypatch.setattr(
        chat, "build_graph_deps", lambda *a, **k: seen.update(args=a, kwargs=k) or "w"
    )
    assert chat.wiring_factory("s", "p", "sink", "STAGED") == "w"  # type: ignore[arg-type]
    assert seen["kwargs"] == {"replay_store": "STAGED"}


@pytest.mark.parametrize(
    "exc", [sqlite3.OperationalError("disk I/O error"), OSError("/cache/secret-content")]
)
def test_other_commit_errors_are_friendly(monkeypatch: pytest.MonkeyPatch, exc: Exception) -> None:
    chat = setup(monkeypatch, "record", run_with(RunStatus.COMPLETED), commit_error=exc)
    go(chat)
    assert FakeMessage.sent[-2:] == ["REPORT", chat.RECORD_COMMIT_ERROR]
    assert str(exc) not in "".join(FakeMessage.sent)


def test_status_as_plain_string_is_committed(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = setup(monkeypatch, "record", run_with("completed"))  # type: ignore[arg-type]
    go(chat)
    assert chat.calls == [(chat.staged, True)]


def test_each_run_opens_its_own_store(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = setup(monkeypatch, "replay", run_with(RunStatus.COMPLETED))
    fresh: list[object] = []

    def open_fresh(_s: Any) -> object:
        fresh.append(object())  # stands for a new RunReplayStore (occurrence counts at 0)
        return fresh[-1]

    monkeypatch.setattr(chat, "open_run_store", open_fresh)
    go(chat)
    go(chat)
    assert len(fresh) == 2 and fresh[0] is not fresh[1]
    assert chat.calls == []  # replay never commits


def test_off_mode_passes_none(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = setup(monkeypatch, "off", run_with(RunStatus.COMPLETED))
    seen: list[Any] = []

    async def run(*_a: Any, wiring_factory: Any, **_k: Any) -> Any:
        monkeypatch.setattr(chat, "build_graph_deps", lambda *a, **k: seen.append(k) or "w")
        monkeypatch.setattr(chat.RetrievalDeps, "from_settings", lambda s: "r")
        wiring_factory("s", "p")
        return {"status": RunStatus.COMPLETED}

    monkeypatch.setattr(chat, "run_planner", run)
    go(chat)
    assert seen == [{"replay_store": None}]
    assert chat.opened == [None]
