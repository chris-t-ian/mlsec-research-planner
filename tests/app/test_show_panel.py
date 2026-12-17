"""The "Show panel" action (offline): re-sends the CURRENT view under a new key, a fixed line
without a panel, buttons only on new milestone and run-end messages, never on a gate ask."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any, ClassVar

import pytest
from card_fixtures import mia_request
from card_model import build_card
from contract_factories import gate1_request
from gate1_model import build_gate1_view

APP_DIR = Path(__file__).resolve().parents[2] / "app"


def mods() -> tuple[Any, Any]:
    return importlib.import_module("panel_render"), importlib.import_module("planner_chat")


class Layer:
    def __init__(self, fail: bool = False) -> None:
        self.shown: list[tuple[str, Any]] = []
        self.fail = fail

    async def show(self, view: Any, key: str) -> None:
        if self.fail:
            raise RuntimeError("down")
        self.shown.append((key, view))

    async def close(self, key: str) -> None: ...


class Msg:
    sent: ClassVar[list[tuple[str, Any]]] = []

    def __init__(self, content: str = "", actions: Any = None, **_k: Any) -> None:
        self.content, self.actions = content, actions
        self.removed = False

    async def remove_actions(self) -> None:
        self.removed = True

    async def send(self) -> None:
        Msg.sent.append((self.content, self.actions))


class Session:
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    def get(self, key: str) -> Any:
        return self.data.get(key)

    def set(self, key: str, value: Any) -> None:
        self.data[key] = value


@pytest.fixture
def chat(monkeypatch: pytest.MonkeyPatch) -> Any:
    _, planner_chat = mods()
    Msg.sent = []
    monkeypatch.setattr(planner_chat.cl, "Message", Msg)
    return planner_chat


async def test_reshow_sends_the_current_view_under_a_new_key_and_the_same_content() -> None:
    panel_render, _ = mods()
    layer = Layer()
    c = panel_render.PanelController(layer, "run1")
    req = mia_request()
    await c.start("idea")
    await c.gate1(build_gate1_view(gate1_request()))
    await c.gate2(build_card(req), req.assessment)
    before = c.view
    n = len(layer.shown)
    assert await c.reshow() is True
    assert len(layer.shown) == n + 1
    key, view = layer.shown[-1]
    assert key not in [k for k, _ in layer.shown[:-1]]
    assert key == f"run1:{before.rev + 1}"
    assert view.model_copy(update={"rev": before.rev}) == before


async def test_reshow_without_a_view_or_after_a_failed_open_does_nothing() -> None:
    panel_render, _ = mods()
    layer = Layer()
    c = panel_render.PanelController(layer, "run1")
    assert await c.reshow() is False and layer.shown == []
    failing = Layer(fail=True)
    c2 = panel_render.PanelController(failing, "run2")
    await c2.start("idea")  # the failure is logged, the panel never opened
    assert await c2.reshow() is False


async def test_the_callback_reshows_the_session_panel(chat: Any, monkeypatch: Any) -> None:
    panel_render, _ = mods()
    layer = Layer()
    c = panel_render.PanelController(layer, "run1")
    await c.start("idea")
    monkeypatch.setattr(chat.cl, "user_session", Session({chat.PANEL_KEY: c}))
    await chat.show_panel()
    assert [k for k, _ in layer.shown] == ["run1:1", "run1:2"]
    assert Msg.sent == []


async def test_no_panel_in_the_session_gives_the_fixed_line(chat: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(chat.cl, "user_session", Session({}))
    await chat.show_panel()
    assert Msg.sent == [("The workspace is only available while the run is open.", None)]


async def test_a_panel_that_never_opened_gives_the_fixed_line(chat: Any, monkeypatch: Any) -> None:
    panel_render, _ = mods()
    c = panel_render.PanelController(Layer(), "run1")
    monkeypatch.setattr(chat.cl, "user_session", Session({chat.PANEL_KEY: c}))
    await chat.show_panel()
    assert [t for t, _ in Msg.sent] == [chat.NO_PANEL_LINE]


async def test_milestones_carry_the_action(chat: Any) -> None:
    await chat.send_milestone("Plan approved. Searching the literature.")
    (_, actions) = Msg.sent[0]
    assert [(a.name, a.label, a.payload) for a in actions] == [("show_panel", "Show panel", {})]


def test_the_action_is_never_part_of_a_gate_ask() -> None:
    for name in ("gate1_render.py", "card_render.py"):
        text = (APP_DIR / name).read_text()
        assert "show_panel" not in text and "Show panel" not in text, name
    _, chat_mod = mods()
    assert chat_mod.show_panel_actions()[0].label == "Show panel"


async def test_only_the_newest_message_carries_the_button(chat: Any, monkeypatch: Any) -> None:
    sent: list[Any] = []

    class Tracking(Msg):
        async def send(self) -> None:
            sent.append(self)

    monkeypatch.setattr(chat.cl, "Message", Tracking)
    monkeypatch.setattr(chat.cl, "user_session", Session({}))
    await chat.send_milestone("one")
    await chat.send_milestone("two")
    await chat.send_with_panel_action("end")
    assert [m.removed for m in sent] == [True, True, False]
    assert all(m.actions for m in sent)


async def test_a_failing_remove_is_logged_not_raised(chat: Any, monkeypatch: Any) -> None:
    class Broken(Msg):
        async def remove_actions(self) -> None:
            raise RuntimeError("gone")

    monkeypatch.setattr(chat.cl, "Message", Broken)
    monkeypatch.setattr(chat.cl, "user_session", Session({}))
    await chat.send_milestone("one")
    await chat.send_milestone("two")  # the old button cannot be removed: still no error
    assert [t for t, _ in Msg.sent] == ["one", "two"]


class _Sink:
    replay_miss_seen = False

    async def suspend(self, *_a: Any) -> None: ...
    async def close_all(self) -> None: ...


class _Layer(Layer):
    def __init__(self, _element_id: str = "") -> None:
        super().__init__()


def _run_chat(chat: Any, monkeypatch: Any, outcome: Any, panel_opens: bool = True) -> None:
    settings = type(
        "S",
        (),
        {
            "llm": type("L", (), {"replay_mode": "off"})(),
            "sources": type("So", (), {"demo_mode": True})(),
            "limits": type("Li", (), {"max_question_chars": 2000})(),
            "security": type("Se", (), {"max_token_chars": 200})(),
        },
    )()
    monkeypatch.setattr(chat.cl, "run_sync", None, raising=False)
    monkeypatch.setattr(chat.cl, "user_session", Session({}))
    monkeypatch.setattr(chat, "get_settings", lambda: settings)
    monkeypatch.setattr(chat, "open_run_store", lambda s: None)
    monkeypatch.setattr(chat, "ProgressSink", lambda *_a, **_k: _Sink())
    monkeypatch.setattr(chat, "ChainlitLayer", lambda: None)
    monkeypatch.setattr(chat, "ChainlitPanel", lambda element_id: Layer(fail=not panel_opens))
    monkeypatch.setattr(chat, "run_end_markdown", lambda *_a: "REPORT")

    async def run(*_a: Any, **_k: Any) -> Any:
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(chat, "run_planner", run)
    import asyncio

    asyncio.new_event_loop().run_until_complete(chat.handle_idea("An idea about probes"))


def _actions_of(text: str) -> Any:
    return next(a for t, a in Msg.sent if t == text)


def test_the_run_end_message_carries_the_action(chat: Any, monkeypatch: Any) -> None:
    from mlsec_planner.contracts import RunStatus

    _run_chat(chat, monkeypatch, {"status": RunStatus.COMPLETED})
    assert [a.name for a in _actions_of("REPORT")] == ["show_panel"]


@pytest.mark.parametrize("kind", ["error", "miss"])
def test_error_and_replay_miss_lines_carry_the_action_when_a_panel_is_open(
    chat: Any, monkeypatch: Any, kind: str
) -> None:
    from demo_mode import REPLAY_MISS_LINE
    from run_end import RUN_FAILED

    from mlsec_planner.llm import ReplayMissError

    outcome = ReplayMissError() if kind == "miss" else RuntimeError("boom")
    _run_chat(chat, monkeypatch, outcome)
    line = REPLAY_MISS_LINE if kind == "miss" else RUN_FAILED
    assert [a.name for a in _actions_of(line)] == ["show_panel"]


def test_error_line_has_no_action_without_an_open_panel(chat: Any, monkeypatch: Any) -> None:
    from run_end import RUN_FAILED

    _run_chat(chat, monkeypatch, RuntimeError("boom"), panel_opens=False)
    assert not _actions_of(RUN_FAILED)
