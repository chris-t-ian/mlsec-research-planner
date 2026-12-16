"""Time order and live status of a whole run: real handle_idea, real cl.Step / cl.Message,
only Chainlit's emitter (the lowest layer) and the Ask* widgets faked. Offline."""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace
from typing import Any

import pytest
from contract_factories import gate1_request, gate2_request

from mlsec_planner.contracts import RunStatus

AVATAR = re.compile(r"^[a-zA-Z0-9_ .-]+$")  # chainlit server.get_avatar


class Wire:
    """What the emitter saw, in order: one entry per send / update / delete."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.phase = ""
        self.loop: Any = None

    def first_sends(self) -> list[dict[str, Any]]:
        seen: set[str] = set()
        out = []
        for kind, d in self.events:
            if kind == "send" and d["id"] not in seen:
                seen.add(d["id"])
                out.append(d)
        return out

    def roots(self, before: str | None = None) -> list[dict[str, Any]]:
        """Top-level rows in screen order: a removed row is gone, an update keeps its place.
        With ``before``: the screen at the moment the step with that id was first sent."""
        rows: list[dict[str, Any]] = []
        for kind, d in self.events:
            if before is not None and d["id"] == before:
                break
            if kind == "send" and d.get("parentId") is None:
                rows.append(d)
            elif kind == "delete":
                rows = [r for r in rows if r["id"] != d["id"]]
        return rows


@pytest.fixture
async def wire(monkeypatch: pytest.MonkeyPatch) -> Wire:
    from chainlit.context import init_http_context
    from chainlit.emitter import BaseChainlitEmitter

    w = Wire()

    async def send_step(self: Any, d: dict[str, Any]) -> None:
        w.events.append(("send", dict(d)))

    async def update_step(self: Any, d: dict[str, Any]) -> None:
        w.events.append(("update", dict(d)))

    async def delete_step(self: Any, d: dict[str, Any]) -> None:
        w.events.append(("delete", dict(d)))

    monkeypatch.setattr(BaseChainlitEmitter, "send_step", send_step)
    monkeypatch.setattr(BaseChainlitEmitter, "update_step", update_step)
    monkeypatch.setattr(BaseChainlitEmitter, "delete_step", delete_step)
    init_http_context()
    return w


def _run_scripted(monkeypatch: pytest.MonkeyPatch, wire: Wire) -> None:
    import card_render
    import chainlit as cl
    import planner_chat as chat
    from card_model import build_card
    from chainlit.context import local_steps

    # the on_message run step is current, as in the app
    run_step = cl.Step(name="on_message", type="run")
    local_steps.set([run_step])

    class Choose:
        def __init__(self, content: str = "", **_k: Any) -> None:
            self.content = content

        async def send(self) -> dict[str, Any]:
            await cl.Message(content="GATE " + self.content).send()
            return {"payload": {"action": "continue" if "Gate1" in wire.phase else "approve"}}

    async def fake_send_card(request: Any) -> Any:
        await cl.Message(content="CARD").send()
        return build_card(request)

    monkeypatch.setattr(cl, "AskActionMessage", Choose)
    monkeypatch.setattr(card_render, "send_card", fake_send_card)
    settings = SimpleNamespace(
        llm=SimpleNamespace(replay_mode="off"),
        sources=SimpleNamespace(demo_mode=False),
        limits=SimpleNamespace(max_question_chars=2000),
        security=SimpleNamespace(max_token_chars=200),
    )
    sinks: list[Any] = []

    def run_sync(coro: Any) -> None:
        asyncio.run_coroutine_threadsafe(coro, wire.loop).result(timeout=10)

    monkeypatch.setattr(cl, "run_sync", run_sync, raising=False)
    monkeypatch.setattr(chat, "get_settings", lambda: settings)
    monkeypatch.setattr(chat, "open_run_store", lambda s: None)
    monkeypatch.setattr(chat, "wiring_factory", lambda s, p, sink, staged=None: sinks.append(sink))
    monkeypatch.setattr(chat, "run_end_markdown", lambda *_a: "REPORT")

    async def fake_run(settings: Any, idea: str, *, wiring_factory: Any, **kw: Any) -> Any:
        wire.loop = asyncio.get_running_loop()
        wiring_factory(settings, None)
        sink = sinks[0]

        def emit(fn: Any, *a: Any, **k: Any) -> Any:
            return asyncio.to_thread(fn, *a, **k)

        async def gate1() -> None:
            wire.phase = "Gate1"
            await emit(sink.step_started, "gate1", "Gate 1", {"pivots_left": 2})
            await kw["ask_gate1"](gate1_request())
            await emit(sink.step_finished, "gate1", {"action": "continue"})

        await emit(sink.step_started, "planner", "Planner", None)
        await emit(sink.step_finished, "planner", None, {"llm_calls": 1})
        await gate1()
        for rnd in (1, 2, 3):
            await emit(sink.step_started, "budget_guard:literature", "x", {"phase": "literature"})
            await emit(sink.step_finished, "budget_guard:literature", {"fits": True}, {})
            for w in ("q1", "q2"):
                sid = f"literature_worker:{w}"

                def worker(sid: str = sid) -> None:
                    sink.step_started(sid, "x", None)
                    sink.tool_result("search_arxiv", {"query": "adversarial"}, {"papers": 2})
                    sink.step_finished(sid, {"papers": 2, "passages": 1}, {"tool_calls": 1})

                await emit(worker)
            await emit(sink.step_finished, "merge", {"papers": 9 * rnd, "passages": 3}, {})
            await emit(
                sink.step_finished,
                "literature_round",
                {"another_round": rnd < 3, "reason": "continue"},
                {"rounds": rnd, "max_rounds": 3},
            )
        await emit(sink.step_finished, "build_judge_context", {"papers": 27, "passages": 5}, {})
        await emit(sink.step_started, "judge", "x", {"papers": 27, "passages": 5})
        await emit(sink.step_finished, "judge_second_pass", {"failed_quotes": 0}, {})
        await emit(sink.step_finished, "judge", "Partially done", {})
        await gate1()  # the second Gate 1: verdict and buttons
        await emit(sink.step_started, "designer", "x", None)
        await emit(sink.step_finished, "designer", {"has_config": True}, {"revision": 0})
        await emit(sink.step_started, "critic", "x", None)
        await emit(sink.step_finished, "critic", {"n_findings": 0, "blocked": False}, {})
        wire.phase = "Gate2"
        await emit(sink.step_started, "gate2", "Gate 2", {"revisions_left": 2})
        await kw["ask_gate2"](gate2_request())
        await emit(sink.step_finished, "gate2", {"action": "approve"})
        await emit(sink.step_started, "writer", "x", None)
        await emit(sink.step_finished, "writer", {"status": "completed"}, {})
        return {"status": RunStatus.COMPLETED}

    monkeypatch.setattr(chat, "run_planner", fake_run)


async def test_gates_follow_their_progress_and_status_is_live(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    import planner_chat as chat

    _run_scripted(monkeypatch, wire)
    await chat.handle_idea("An idea about adversarial robustness of probes")

    roots = wire.roots()
    names = [r["name"] for r in roots if r["type"] == "tool"]
    # step names (messages carry the author name, which is configured, not built here)
    steps = [d for d in wire.first_sends() if d["type"] == "tool"]
    assert not [d["name"] for d in steps if not AVATAR.match(d["name"])]
    # messages and progress share a parent: the top level, never the run step
    messages = [d for d in wire.first_sends() if d["type"] == "assistant_message"]
    assert messages and all(m["parentId"] is None for m in messages)

    gate_idx = [i for i, r in enumerate(roots) if r["output"].startswith("GATE")]
    assert len(gate_idx) == 3  # Gate 1, Gate 1 again, Gate 2

    def idx(pred: Any, start: int = 0) -> int:
        return next(i for i, r in enumerate(roots) if i >= start and pred(r))

    planner = idx(lambda r: r["name"] == "Planner")
    judge = idx(lambda r: r["name"] == "Novelty judge")
    designer = idx(lambda r: r["name"].startswith("Experiment designer"))
    critic = idx(lambda r: r["name"] == "Critic")
    lit = idx(lambda r: r["name"].startswith("Literature search"))
    assert planner < gate_idx[0] < lit < judge < gate_idx[1] < designer < critic < gate_idx[2]
    # at every gate the last progress row above the gate messages is the status
    for g in gate_idx:
        then = wire.roots(before=roots[g]["id"])
        last_row = [r for r in then if r["type"] == "tool"][-1]
        assert last_row["name"] == "Status" and last_row["output"] == "Waiting for your decision."
    # the group is one summary row
    assert roots[lit]["name"] == "Literature search"
    final_titles = [
        d["name"]
        for k, d in wire.events
        if k == "update" and d["name"].startswith("Literature search")
    ]
    assert final_titles == ["Literature search - 3 rounds - 27 papers"]
    # no literature detail at the top level: workers and tool calls sit under a parent
    assert not [n for n in names if n.startswith(("Literature worker", "Search"))]

    status = [(k, d) for k, d in wire.events if d["name"] == "Status" and k != "delete"]
    texts = [d["output"] for _, d in status]
    for wanted in (
        "Planning the research",
        "Searching literature: round 1, worker q1",
        "Searching literature: round 2 of 3, worker q2",
        "Judging novelty",
        "Designing the experiment",
        "Checking the design",
    ):
        assert wanted in texts, wanted
    assert texts.count("Waiting for your decision.") == 3
    assert texts[-1] == "Finished."
    # running = no end; at a gate and at the end it is finalised (end set)
    for _, d in status:
        if d["output"] in ("Waiting for your decision.", "Finished."):
            assert d["end"]
        else:
            assert not d["end"]
    assert roots[-2]["name"] == "Status"  # the last row before the report
    assert [m["output"] for m in messages][-1] == "REPORT"


async def test_run_that_stops_shows_a_final_stopped_status(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    import planner_chat as chat

    _run_scripted(monkeypatch, wire)

    # a run that fails after one step
    sinks: list[Any] = []
    monkeypatch.setattr(chat, "wiring_factory", lambda s, p, sink, staged=None: sinks.append(sink))

    async def failing(settings: Any, idea: str, *, wiring_factory: Any, **kw: Any) -> Any:
        wiring_factory(settings, None)
        wire.loop = asyncio.get_running_loop()
        await asyncio.to_thread(sinks[0].step_started, "judge", "x", None)
        raise RuntimeError("boom")

    monkeypatch.setattr(chat, "run_planner", failing)
    await chat.handle_idea("An idea about adversarial robustness of probes")
    status = [d["output"] for k, d in wire.events if d["name"] == "Status" and k != "delete"]
    assert status[-1] == "Stopped before it finished."


def test_avatar_safe_names() -> None:
    from progress_model import KNOWN_STEP_KINDS, avatar_safe, step_info

    assert avatar_safe("Budget check (literature)") == "Budget check - literature"
    assert avatar_safe("Novelty judge, second pass") == "Novelty judge - second pass"
    assert avatar_safe("brand\\_new\\_step") == "brand_new_step"
    assert avatar_safe("<>") == "Step"
    for kind in KNOWN_STEP_KINDS:
        for sid in (kind, f"{kind}:literature", f"{kind}:2"):
            assert AVATAR.match(avatar_safe(step_info(sid).name)), sid


def test_tool_call_from_a_thread_without_worker_context_is_not_top_level() -> None:
    import threading

    from test_progress_render import sink_and_layer

    sink, layer = sink_and_layer()
    sink.step_started("literature_worker:q1", "x", None)  # worker context set in this thread
    t = threading.Thread(
        target=lambda: sink.tool_result("search_arxiv", {"query": "q"}, {"papers": 1})
    )
    t.start()
    t.join()  # a fresh thread: no worker context
    tool = layer.open_of("Search arxiv")
    assert tool[3] == layer.open_of("Literature worker q1")[1]  # the only open worker


class _StatusLog:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, bool]] = []

    async def show(self, text: str, state: str, move: bool) -> None:
        self.calls.append((text, state, move))


def test_close_all_without_a_started_run_sends_no_status() -> None:
    from progress_render import ProgressSink
    from test_progress_render import FakeLayer, run_inline

    status = _StatusLog()
    sink = ProgressSink(FakeLayer(), run_inline, status)
    run_inline(sink.close_all())
    assert status.calls == []


def test_status_never_runs_again_after_close_all() -> None:
    from progress_render import ProgressSink
    from test_progress_render import FakeLayer, run_inline

    status = _StatusLog()
    sink = ProgressSink(FakeLayer(), run_inline, status)
    sink.step_started("judge", "x", None)
    run_inline(sink.close_all())
    final = list(status.calls)
    assert final[-1][1] == "stopped"
    sink.step_started("critic", "x", None)  # a late event from a worker thread
    sink.tool_result("search_arxiv", {"query": "q"}, {"papers": 1})
    assert status.calls == final


async def _handle_without_run(monkeypatch: pytest.MonkeyPatch, wire: Wire, *, reject: bool) -> None:
    import planner_chat as chat

    _run_scripted(monkeypatch, wire)
    if reject:
        monkeypatch.setattr(
            chat,
            "check_idea",
            lambda idea, settings: SimpleNamespace(ok=False, message="REJECTED", text=""),
        )
    else:
        from mlsec_planner.config import ConfigError

        def boom(*_a: Any) -> Any:
            raise ConfigError("bad")

        monkeypatch.setattr(chat, "run_planner", boom)
    await chat.handle_idea("x")


@pytest.mark.parametrize("reject", [True, False])
async def test_rejected_idea_and_setup_error_show_no_status_row(
    monkeypatch: pytest.MonkeyPatch, wire: Wire, reject: bool
) -> None:
    await _handle_without_run(monkeypatch, wire, reject=reject)
    assert not [d for _, d in wire.events if d["name"] == "Status"]
    assert [d["output"] for k, d in wire.events if k == "send"]  # the friendly message
