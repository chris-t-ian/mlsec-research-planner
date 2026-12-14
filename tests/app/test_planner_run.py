"""Interrupt/resume loop with a fake compiled graph (offline, no LLM)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, ClassVar

import planner_run
import pytest
from card_fixtures import mia_request
from contract_factories import gate1_request, llm_call, research_report
from langgraph.types import Command
from planner_run import drive_graph, run_planner
from run_end import RUN_FAILED, cost_line, run_end_markdown

from mlsec_planner.config import get_settings
from mlsec_planner.contracts import Gate1Decision, Gate2Decision, RunStatus


def interrupt(request: Any) -> dict[str, Any]:
    return {"__interrupt__": [SimpleNamespace(value=request)]}


class FakeGraph:
    """Replays scripted results; records every invoke input."""

    def __init__(self, results: list[Any]) -> None:
        self.results = list(results)
        self.inputs: list[Any] = []

    def invoke(self, value: Any, config: Any) -> Any:
        self.inputs.append(value)
        item = self.results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class Asker:
    def __init__(self, gate1: list[Gate1Decision], gate2: list[Gate2Decision]) -> None:
        self.gate1, self.gate2 = list(gate1), list(gate2)
        self.seen: list[Any] = []

    async def ask_gate1(self, request: Any) -> Gate1Decision:
        self.seen.append(request)
        return self.gate1.pop(0)

    async def ask_gate2(self, request: Any) -> Gate2Decision:
        self.seen.append(request)
        return self.gate2.pop(0)


async def inline(fn: Any, *args: Any) -> Any:
    return fn(*args)


async def drive(graph: FakeGraph, asker: Asker) -> Any:
    return await drive_graph(
        graph,
        {"run_id": "r"},  # type: ignore[typeddict-item]
        {},
        ask_gate1=asker.ask_gate1,
        ask_gate2=asker.ask_gate2,
        offload=inline,
    )


CONT = Gate1Decision(action="continue")
APPROVE = Gate2Decision(action="approve")


async def test_continue_then_approve() -> None:
    g1, g2 = gate1_request(), mia_request()
    final = {"status": RunStatus.COMPLETED}
    graph = FakeGraph([interrupt(g1), interrupt(g2), final])
    asker = Asker([CONT], [APPROVE])
    assert await drive(graph, asker) == final
    assert asker.seen == [g1, g2]
    resumes = graph.inputs[1:]
    assert all(isinstance(c, Command) for c in resumes)
    assert [c.resume for c in resumes] == [CONT, APPROVE]


async def test_refine_path_asks_gate1_again() -> None:
    refine = Gate1Decision(action="refine", refined_idea="a sharper idea")
    graph = FakeGraph([interrupt(gate1_request()), interrupt(gate1_request()), {"status": "x"}])
    asker = Asker([refine, CONT], [])
    await drive(graph, asker)
    assert [c.resume for c in graph.inputs[1:]] == [refine, CONT]


async def test_stop_at_gate1() -> None:
    stop = Gate1Decision(action="stop")
    final = {"status": RunStatus.STOPPED_BY_USER}
    graph = FakeGraph([interrupt(gate1_request()), final])
    assert await drive(graph, Asker([stop], [])) == final
    assert graph.inputs[1].resume == stop


async def test_invalid_resume_reinterrupts_with_error_and_asks_again() -> None:
    again = gate1_request(error="refine needs refined_idea or edited_plan")
    graph = FakeGraph([interrupt(gate1_request()), interrupt(again), {"status": "x"}])
    asker = Asker([CONT, CONT], [])
    await drive(graph, asker)
    assert asker.seen[1].error == "refine needs refined_idea or edited_plan"
    assert len(graph.inputs) == 3


class FakeWiring:
    def __init__(self) -> None:
        self.deps = object()
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


async def _run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, graph: FakeGraph, asker: Asker
) -> tuple[Any, FakeWiring]:
    wiring = FakeWiring()
    monkeypatch.setattr(planner_run, "build_graph", lambda deps: graph)
    monkeypatch.setattr(planner_run, "RUNS_DIR", tmp_path / "runs" / "app")
    assert planner_run.checkpoint_path("x").parent == tmp_path / "runs" / "app"
    paths: list[Any] = []

    def factory(settings: Any, path: Any) -> FakeWiring:
        paths.append(path)
        return wiring

    result = await run_planner(
        get_settings(),
        "an idea",
        wiring_factory=factory,  # type: ignore[arg-type]
        ask_gate1=asker.ask_gate1,
        ask_gate2=asker.ask_gate2,
        offload=inline,
        run_id="app-test",
    )
    assert paths[0].name == "app-test.checkpoints.sqlite"
    assert paths[0].is_relative_to(tmp_path)
    return result, wiring


async def test_wiring_closed_on_success(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    graph = FakeGraph([interrupt(gate1_request()), {"status": RunStatus.COMPLETED}])
    result, wiring = await _run(monkeypatch, tmp_path, graph, Asker([CONT], []))
    assert result["status"] == RunStatus.COMPLETED
    assert wiring.closed == 1
    assert graph.inputs[0]["idea"] == "an idea" and graph.inputs[0]["run_id"] == "app-test"


async def test_wiring_closed_on_exception(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    graph = FakeGraph([RuntimeError("boom")])
    wiring = FakeWiring()
    monkeypatch.setattr(planner_run, "build_graph", lambda deps: graph)
    monkeypatch.setattr(planner_run, "RUNS_DIR", tmp_path)
    with pytest.raises(RuntimeError):
        await run_planner(
            get_settings(),
            "an idea",
            wiring_factory=lambda s, p: wiring,  # type: ignore[arg-type, return-value]
            ask_gate1=Asker([], []).ask_gate1,
            ask_gate2=Asker([], []).ask_gate2,
            offload=inline,
        )
    assert wiring.closed == 1


def test_run_end_variants() -> None:
    assert "stopped at your request" in run_end_markdown({"status": RunStatus.STOPPED_BY_USER})
    assert "budget" in run_end_markdown({"status": RunStatus.BUDGET_EXHAUSTED})
    assert "Traceback" not in RUN_FAILED
    state: Any = {"report": research_report(), "llm_calls": [llm_call(), llm_call(usd=0.002)]}
    md = run_end_markdown(state)
    assert "Research plan report" in md and "Cost: $0.0030 in 2 LLM calls." in md
    assert cost_line({}) is None


def test_run_end_after_a_gate_timeout_has_its_own_line() -> None:
    from run_end import TIMEOUT_STOP_LINE

    state: Any = {"status": RunStatus.STOPPED_BY_USER}
    md = run_end_markdown(state, timed_out=True)
    assert md == TIMEOUT_STOP_LINE and "at your request" not in md
    assert "at your request" in run_end_markdown(state)
    assert "budget" in run_end_markdown({"status": RunStatus.BUDGET_EXHAUSTED}, timed_out=True)


class _NoAnswer:
    def __init__(self, *a: Any, **k: Any) -> None:
        pass

    async def send(self) -> None:
        return None


class _Msg(_NoAnswer):
    sent: ClassVar[list[str]] = []

    def __init__(self, content: str = "", **k: Any) -> None:
        _Msg.sent.append(content)


@pytest.fixture
async def chainlit_context() -> None:
    from chainlit.context import init_http_context

    init_http_context()


async def test_gate_timeouts_stop(monkeypatch: pytest.MonkeyPatch, chainlit_context: None) -> None:
    import card_render
    import chainlit as cl
    import gate1_render
    from card_model import build_card
    from gate1_model import TIMEOUT_NOTICE

    async def fake_send_card(request: Any) -> Any:
        return build_card(request)

    monkeypatch.setattr(cl, "AskActionMessage", _NoAnswer)
    monkeypatch.setattr(cl, "Message", _Msg)
    monkeypatch.setattr(card_render, "send_card", fake_send_card)
    _Msg.sent = []
    d1 = await gate1_render.ask_gate1(gate1_request())
    d2 = await card_render.ask_gate2(mia_request())
    assert d1.action == "stop" and d2.action == "stop"
    assert _Msg.sent.count(TIMEOUT_NOTICE) == 2


class _Choose(_NoAnswer):
    choice = ""

    async def send(self) -> dict[str, Any]:  # type: ignore[override]
        return {"payload": {"action": _Choose.choice}}


async def test_free_text_timeouts_stop_with_notice(
    monkeypatch: pytest.MonkeyPatch, chainlit_context: None
) -> None:
    """Refine at Gate 1 and revise at Gate 2: the AskUserMessage times out (None)."""
    import card_render
    import chainlit as cl
    import gate1_render
    from card_model import build_card
    from gate1_model import TIMEOUT_NOTICE

    async def fake_send_card(request: Any) -> Any:
        return build_card(request)

    monkeypatch.setattr(cl, "AskActionMessage", _Choose)
    monkeypatch.setattr(cl, "AskUserMessage", _NoAnswer)
    monkeypatch.setattr(cl, "Message", _Msg)
    monkeypatch.setattr(card_render, "send_card", fake_send_card)
    hits: list[int] = []
    _Msg.sent = []
    _Choose.choice = "refine"
    d1 = await gate1_render.ask_gate1(gate1_request(), lambda: hits.append(1))
    _Choose.choice = "revise"
    d2 = await card_render.ask_gate2(mia_request(), lambda: hits.append(2))
    assert d1.action == "stop" and d2.action == "stop"
    assert _Msg.sent.count(TIMEOUT_NOTICE) == 2
    assert hits == [1, 2]


class _TooLongThenNone:
    """AskUserMessage fake: an over-long text first, then a timeout (None)."""

    calls: ClassVar[int] = 0

    def __init__(self, *a: Any, **k: Any) -> None: ...

    async def send(self) -> dict[str, Any] | None:
        _TooLongThenNone.calls += 1
        return {"output": "x " * 3000} if _TooLongThenNone.calls % 2 else None


async def test_timeout_after_a_rejection_stops(
    monkeypatch: pytest.MonkeyPatch, chainlit_context: None
) -> None:
    import card_render
    import chainlit as cl
    import gate1_render
    from card_model import build_card
    from gate1_model import TIMEOUT_NOTICE

    async def fake_send_card(request: Any) -> Any:
        return build_card(request)

    monkeypatch.setattr(cl, "AskActionMessage", _Choose)
    monkeypatch.setattr(cl, "AskUserMessage", _TooLongThenNone)
    monkeypatch.setattr(cl, "Message", _Msg)
    monkeypatch.setattr(card_render, "send_card", fake_send_card)
    _TooLongThenNone.calls = 0
    hits: list[int] = []
    _Msg.sent = []
    _Choose.choice = "refine"
    d1 = await gate1_render.ask_gate1(gate1_request(), lambda: hits.append(1))
    _Choose.choice = "revise"
    d2 = await card_render.ask_gate2(mia_request(), lambda: hits.append(2))
    assert d1.action == "stop" and d2.action == "stop"
    assert hits == [1, 2]
    assert _Msg.sent.count(TIMEOUT_NOTICE) == 2
    assert any("Your idea is too long" in m for m in _Msg.sent)
    assert any("Your feedback is too long" in m for m in _Msg.sent)


def test_logging_guard_restores_root_level_and_handlers() -> None:
    """Self-contained: drive the guard by hand around a real configure_logging call."""
    import logging

    from logging_state import logging_guard

    from mlsec_planner.config import configure_logging

    root = logging.getLogger()
    outer_level, outer_handlers = root.level, list(root.handlers)
    noisy = logging.getLogger("httpx")
    noisy_level = noisy.level
    guard = logging_guard()
    next(guard)
    try:
        noisy.setLevel(logging.ERROR if noisy_level != logging.ERROR else logging.DEBUG)
        root.setLevel(logging.CRITICAL)  # a known starting point inside the guard
        configure_logging("DEBUG")
        assert root.level == logging.DEBUG  # the leak is real
        extra = logging.NullHandler()
        root.addHandler(extra)
    finally:
        # restore to what the guard snapshotted (CRITICAL was set after the snapshot)
        for _ in guard:
            pass
    assert root.level == outer_level
    assert root.handlers == outer_handlers
    assert noisy.level == noisy_level  # a named (noisy) logger gets its level back too


class _Replies:
    """AskUserMessage fake: returns the queued outputs in order."""

    queue: ClassVar[list[str]] = []

    def __init__(self, *a: Any, **k: Any) -> None: ...

    async def send(self) -> dict[str, Any]:
        return {"output": _Replies.queue.pop(0)}


async def test_refined_idea_and_feedback_are_checked(
    monkeypatch: pytest.MonkeyPatch, chainlit_context: None
) -> None:
    """Over-long free text is rejected with a friendly message and asked again; a valid text
    reaches the decision normalized."""
    import card_render
    import chainlit as cl
    import gate1_render
    from card_model import build_card

    async def fake_send_card(request: Any) -> Any:
        return build_card(request)

    monkeypatch.setattr(cl, "AskActionMessage", _Choose)
    monkeypatch.setattr(cl, "AskUserMessage", _Replies)
    monkeypatch.setattr(cl, "Message", _Msg)
    monkeypatch.setattr(card_render, "send_card", fake_send_card)
    _Msg.sent = []
    _Choose.choice = "refine"
    _Replies.queue = ["x " * 3000, "MIA on\u200b TVAE"]
    d1 = await gate1_render.ask_gate1(gate1_request())
    assert d1.refined_idea == "MIA on TVAE"
    _Choose.choice = "revise"
    _Replies.queue = ["y " * 3000, "use fewer seeds"]
    d2 = await card_render.ask_gate2(mia_request())
    assert d2.feedback == "use fewer seeds"
    assert sum("too long" in m for m in _Msg.sent) == 2
