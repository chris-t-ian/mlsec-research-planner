"""Time order and live status of a whole run: real handle_idea, real cl.Step / cl.Message,
only Chainlit's emitter (the lowest layer) and the Ask* widgets faked. Offline."""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from contract_factories import gate1_request, gate2_request

from mlsec_planner.contracts import RunStatus

AVATAR = re.compile(r"^[a-zA-Z0-9_ .-]+$")  # chainlit server.get_avatar


class StoppedAtGate(Exception):
    """The scripted run's user stopped at a gate."""


class Wire:
    """What the emitter saw, in order: one entry per send / update / delete."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.phase = ""
        self.choices: dict[str, str] = {}  # phase -> action, overrides the scripted answer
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


class FakePanelLayer:
    """The panel layer of the app, recorded instead of sent."""

    shown: ClassVar[list[tuple[str, Any]]] = []
    closed: ClassVar[list[str]] = []

    def __init__(self, element_id: str) -> None:
        self.id = element_id

    async def show(self, view: Any, key: str) -> None:
        FakePanelLayer.shown.append((key, view))

    async def close(self, key: str) -> None:
        FakePanelLayer.closed.append(key)


def _run_scripted(
    monkeypatch: pytest.MonkeyPatch, wire: Wire, developer: bool = True
) -> None:  # the step rows of these tests are the developer view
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
            default = "continue" if "Gate1" in wire.phase else "approve"
            action = wire.choices.get(wire.phase, default)
            if action == "timeout":
                return None  # the ask ran into its timeout
            return {"payload": {"action": action}}

    class Reply:
        def __init__(self, *a: Any, **k: Any) -> None: ...

        async def send(self) -> dict[str, Any]:
            return {"output": "A refined idea about probes"}

    async def fake_send_card(request: Any) -> Any:
        await cl.Message(content="CARD").send()
        return build_card(request)

    monkeypatch.setattr(cl, "AskActionMessage", Choose)
    monkeypatch.setattr(cl, "AskUserMessage", Reply)
    monkeypatch.setattr(card_render, "send_card", fake_send_card)
    monkeypatch.setattr(chat, "developer_view", lambda: developer)
    monkeypatch.setattr(chat, "ChainlitPanel", FakePanelLayer)
    FakePanelLayer.shown, FakePanelLayer.closed = [], []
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

    async def scripted_run(settings: Any, idea: str, *, wiring_factory: Any, **kw: Any) -> Any:
        wire.loop = asyncio.get_running_loop()
        wiring_factory(settings, None)
        sink = sinks[0]

        def emit(fn: Any, *a: Any, **k: Any) -> Any:
            return asyncio.to_thread(fn, *a, **k)

        async def gate1() -> None:
            wire.phase = "Gate1"
            await emit(sink.step_started, "gate1", "Gate 1", {"pivots_left": 2})
            decision = await kw["ask_gate1"](gate1_request())
            if decision.action == "stop":
                raise StoppedAtGate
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
        decision2 = await kw["ask_gate2"](gate2_request())
        if decision2.action == "stop":
            raise StoppedAtGate
        await emit(sink.step_finished, "gate2", {"action": "approve"})
        await emit(sink.step_started, "writer", "x", None)
        await emit(sink.step_finished, "writer", {"status": "completed"}, {})
        return {"status": RunStatus.COMPLETED}

    async def fake_run(settings: Any, idea: str, **kw: Any) -> Any:
        try:
            return await scripted_run(settings, idea, **kw)
        except StoppedAtGate:  # like the real graph: the writer still runs for a stopped run
            sink = sinks[0]
            await asyncio.to_thread(sink.step_started, "writer", "x", None)
            await asyncio.to_thread(sink.step_finished, "writer", {"status": "stopped"}, {})
            return {"status": RunStatus.STOPPED_BY_USER}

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
    # the activity text is visible without expanding the row (open by default)
    assert all(
        d["defaultOpen"] is True for k, d in wire.events if d["name"] == "Status" and k != "delete"
    )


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


# ------------------------------------------------------------------ user view (quiet) and panel

COPIES = {"Research plan - text copy", "Experiment plan - text copy"}


async def test_user_view_has_no_step_rows_and_shows_milestones(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    import planner_chat as chat

    _run_scripted(monkeypatch, wire, developer=False)
    await chat.handle_idea("An idea about adversarial robustness of probes")
    roots = wire.roots()
    latest: dict[str, dict[str, Any]] = {}
    for _k, d in wire.events:  # last state of every step (the send holds only the first)
        latest[d["id"]] = d
    names = [latest[r["id"]]["name"] for r in roots if r["type"] == "tool"]
    # P2: the top-level rows are the progress cards (one per stretch between two decisions);
    # the status row, the milestone messages and the text copies are inside or gone
    assert names == [
        "Plan ready",
        "Plan ready",  # the scripted second Gate 1 has no verdict
        "Experiment design - critic 1 round",
        "Report ready",
    ], names
    cards = {r["id"]: r for r in roots if r["type"] == "tool"}
    copies = [d for d in wire.first_sends() if d["name"] in COPIES]
    assert sorted(d["name"] for d in copies) == sorted(
        ["Research plan - text copy"] * 2 + ["Experiment plan - text copy"]
    )
    assert all(d["parentId"] in cards for d in copies)  # nested in a card, not top-level
    texts = [r["output"] for r in roots if r["type"] == "assistant_message"]
    assert texts.count("Diagrams") == 0  # user view: the diagrams are SVG in the panel
    assert [t for t in texts if not t.startswith(("GATE", "REPORT", "Diagrams"))] == []
    final = {i: latest[i] for i in cards}
    # the done lines of each card, card by card, in order
    assert [final[r["id"]]["output"].splitlines() for r in roots if r["type"] == "tool"] == [
        ["- done: Planning the research"],
        [
            "- done: Plan approved. Searching the literature.",
            "- done: Searching literature",
            "- done: Merging the literature results",
            "- done: Search finished: 3 rounds, 27 papers.",
            "- done: Preparing the evidence for the judge",
            "- done: Judging novelty",
            "- done: Judging novelty, second pass",
        ],
        [
            "- done: Plan approved. Searching the literature.",
            "- done: Designing the experiment",
            "- done: Verdict: Partially done.",
            "- done: Checking the design",
        ],
        ["- done: Experiment plan approved.", "- done: Writing the report"],
    ]
    assert all(d["end"] for d in final.values())  # every card ends (collapses) at its gate
    assert len(roots) <= 16  # AC2: at most 16 rows before the report
    assert texts[-1] == "REPORT"
    steps = " ".join(d["output"] for _, d in wire.events if d["type"] == "tool")
    assert "pivot" not in steps.lower() and "regex" not in steps.lower()


async def test_gate_message_is_the_last_row_below_the_waiting_status(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    import planner_chat as chat

    for developer in (False, True):
        wire.events.clear()
        _run_scripted(monkeypatch, wire, developer=developer)
        await chat.handle_idea("An idea about adversarial robustness of probes")
        roots = wire.roots()
        shown = [r["output"] for r in roots if r["type"] == "assistant_message"]
        assert shown.count("Diagrams") == (1 if developer else 0)  # Plotly message: developer only
        gates = [i for i, r in enumerate(roots) if r["output"].startswith("GATE")]
        assert len(gates) == 3
        for g in gates:
            above = wire.roots(before=roots[g]["id"])
            if developer:
                assert above[-1]["name"] == "Status"  # directly under the waiting status
                assert above[-1]["output"] == "Waiting for your decision."
                copy = [r for r in above if r["name"].endswith("text copy")]
                assert copy  # the text copy is above the status
                continue
            # user view: the closed card is the row above the gate message (the Gate 2 diagrams
            # message may sit between), its text copy is nested inside it
            row = [r for r in above if r["type"] == "tool"][-1]
            closed = [d for _k, d in wire.events if d["id"] == row["id"]][-1]
            assert closed["name"] != "Status" and closed["end"]  # closed at its gate
            tail = above[-2:] if above[-1]["output"] == "Diagrams" else above[-1:]
            assert tail[0] is row
            nested = [
                d
                for d in wire.first_sends()
                if d["parentId"] == row["id"] and d["name"].endswith("text copy")
            ]
            assert nested


def without_stepper_only_updates(shown: list[tuple[str, Any]]) -> list[tuple[str, Any]]:
    """Drop the updates that changed only the live stepper (P2). An entry is dropped only when
    it equals its predecessor in everything but rev, select_rev and phases AND its phases differ:
    an identical duplicate (a double send) is kept and still fails the tests that pin the list."""
    ignore = {"rev": 0, "phases": (), "select_rev": 0}
    kept: list[tuple[str, Any]] = []
    for key, view in shown:
        if kept:
            prev = kept[-1][1]
            same = prev.model_copy(update=ignore) == view.model_copy(update=ignore)
            if same and prev.phases != view.phases:
                continue
        kept.append((key, view))
    return kept


async def test_panel_is_updated_only_at_start_gates_and_end(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    import planner_chat as chat

    _run_scripted(monkeypatch, wire, developer=False)
    await chat.handle_idea("An idea about adversarial robustness of probes")
    keys = [k for k, _ in FakePanelLayer.shown]
    assert len({k.split(":")[0] for k in keys}) == 1  # one run id
    # new key every time (stepper-only updates included)
    assert keys == [f"{keys[0].split(':')[0]}:{n}" for n in range(1, len(keys) + 1)]
    views = without_stepper_only_updates(FakePanelLayer.shown)
    assert [(v.state, v.banner, v.selected) for _, v in views] == [
        ("running", "Planning the research", "plan"),  # row 2
        ("waiting", "Waiting for your decision", "plan"),  # row 4
        ("running", "Searching the literature", "plan"),  # decision: start the search
        ("waiting", "Waiting for your decision", "plan"),  # Gate 1 again (fake request)
        ("running", "Searching the literature", "plan"),
        ("waiting", "Waiting for your decision", "experiment"),  # row 10
        ("running", "Writing the report", "experiment"),  # decision: approve
        ("done", "Finished", "report"),  # row 12: the Report tab is selected
    ]
    assert views[0][1].plan.idea == "An idea about adversarial robustness of probes"
    assert FakePanelLayer.closed == []


async def test_failed_run_stops_the_panel_with_the_fixed_line(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    import planner_chat as chat
    from run_end import RUN_FAILED

    _run_scripted(monkeypatch, wire, developer=False)

    async def failing(settings: Any, idea: str, **kw: Any) -> Any:
        raise RuntimeError("boom: secret-content")

    monkeypatch.setattr(chat, "run_planner", failing)
    await chat.handle_idea("An idea about adversarial robustness of probes")
    last = FakePanelLayer.shown[-1][1]
    assert last.state == "stopped" and last.banner == RUN_FAILED
    assert "secret-content" not in str(last.to_props())


async def test_setup_error_closes_the_panel_and_invalid_idea_never_opens_it(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    import planner_chat as chat

    from mlsec_planner.config import ConfigError

    async def setup_fails(settings: Any, idea: str, **kw: Any) -> Any:
        raise ConfigError("bad")

    _run_scripted(monkeypatch, wire, developer=False)
    monkeypatch.setattr(chat, "run_planner", setup_fails)
    await chat.handle_idea("An idea about adversarial robustness of probes")
    assert FakePanelLayer.closed and FakePanelLayer.closed[0].endswith(":close")
    assert [m for m in wire.events if m[1]["output"] == chat.SETUP_ERROR]
    FakePanelLayer.shown, FakePanelLayer.closed = [], []
    await _handle_without_run(monkeypatch, wire, reject=True)  # rejected idea
    assert FakePanelLayer.shown == [] and FakePanelLayer.closed == []


async def _panel_after(
    monkeypatch: pytest.MonkeyPatch, wire: Wire, choices: dict[str, str]
) -> list[Any]:
    import planner_chat as chat

    _run_scripted(monkeypatch, wire, developer=False)
    wire.choices = choices
    await chat.handle_idea("An idea about adversarial robustness of probes")
    return [v for _, v in without_stepper_only_updates(FakePanelLayer.shown)]


async def test_decision_updates_the_panel_once_with_a_fixed_banner(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    views = await _panel_after(monkeypatch, wire, {"Gate1": "refine"})
    after = views[2]  # right after the first Gate 1 answer
    assert (after.state, after.banner) == ("running", "Planning again")
    assert after.plan is not None and after.plan.idea == "A refined idea about probes"
    assert after.plan.restated is None and after.verdict is None and after.experiment is None
    assert after.selected == "plan"

    FakePanelLayer.shown = []
    views = await _panel_after(monkeypatch, wire, {"Gate2": "revise"})
    after = views[-2]  # the update before the final "Finished"
    assert after.banner == "Revision in progress. This is the previous version."
    assert after.experiment is not None and after.selected == "experiment"  # previous version

    FakePanelLayer.shown = []
    views = await _panel_after(monkeypatch, wire, {"Gate2": "stop"})
    stop = views[-1]
    assert stop.state == "stopped" and stop.banner.startswith("The run was stopped")
    assert stop.experiment is not None

    FakePanelLayer.shown = []
    views = await _panel_after(monkeypatch, wire, {"Gate1": "stop"})
    assert views[2].state == "stopped" and views[2].plan is not None


async def test_design_anyway_banner_after_a_verdict_gate(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    import planner_chat as chat
    from contract_factories import assessment

    _run_scripted(monkeypatch, wire, developer=False)
    orig = chat.build_gate1_view

    def with_verdict(request: Any) -> Any:
        return orig(request.model_copy(update={"assessment": assessment()}))

    monkeypatch.setattr(chat, "build_gate1_view", with_verdict)
    await chat.handle_idea("An idea about adversarial robustness of probes")
    banners = [v.banner for _, v in FakePanelLayer.shown]
    assert "Designing the experiment" in banners and "Searching the literature" not in banners


STOP_USER = "The run was stopped at your request. Nothing more was done."
STOP_TIMEOUT = "The run was stopped because no answer arrived in time. Nothing more was done."


@pytest.mark.parametrize(
    ("choices", "line"),
    [
        ({"Gate1": "stop"}, STOP_USER),
        ({"Gate2": "stop"}, STOP_USER),
        ({"Gate1": "timeout"}, STOP_TIMEOUT),
        ({"Gate2": "timeout"}, STOP_TIMEOUT),
    ],
)
async def test_stop_and_timeout_end_with_the_fixed_line_not_finished(
    monkeypatch: pytest.MonkeyPatch, wire: Wire, choices: dict[str, str], line: str
) -> None:
    import planner_chat as chat

    _run_scripted(monkeypatch, wire, developer=False)
    wire.choices = choices
    await chat.handle_idea("An idea about adversarial robustness of probes")
    views = [v for _, v in FakePanelLayer.shown]
    last = views[-1]
    assert last.state == "stopped" and last.banner == line
    assert "Finished" not in [v.banner for v in views]
    # the decision update shows the line; the run end sends ONE more update that carries the
    # Report tab (changed from "== 1": the report needs the final state, known only at the end)
    assert [v.banner for v in views].count(line) == 2
    assert last.report is not None and last.selected == "report"
    assert views[-2].report is None
    # the last card ends honestly and no card says it is done (9ec0ef0 behaviour, P2 form)
    cards = [r for r in wire.roots() if r["type"] == "tool"]
    assert not [d for _, d in wire.events if d["name"] == "Status"]  # the card replaces the row
    last = [d for k, d in wire.events if d["id"] == cards[-1]["id"]][-1]
    assert last["name"] == ("Timed out" if line == STOP_TIMEOUT else "Stopped") and last["end"]
    assert last["isError"]  # marked, as the old Status row was
    titles = {d["name"] for _, d in wire.events if d["type"] == "tool"}
    assert "Report ready" not in titles and "Finished." not in titles


async def test_the_panel_carries_the_live_stepper_from_events_gates_and_the_end(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    import planner_chat as chat

    _run_scripted(monkeypatch, wire, developer=False)
    await chat.handle_idea("An idea about adversarial robustness of probes")
    views = [v for _, v in FakePanelLayer.shown]
    assert all(len(v.phases) == 6 for v in views)
    waiting = [v for v in views if v.banner == "Waiting for your decision"]
    assert waiting[0].phases[0].status == "waiting"  # Gate 1 without a verdict: plan waits
    assert [p.status for p in waiting[-1].phases][-2:] == ["waiting", "pending"]  # Gate 2
    assert {p.status for p in views[-1].phases} == {"done"}  # completed run
    assert views[-1].state == "done"


async def test_a_stopped_run_stops_one_phase_in_the_panel(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    views = await _panel_after(monkeypatch, wire, {"Gate1": "stop"})
    stopped = [p for p in views[-1].phases if p.status == "stopped"]
    assert [p.key for p in stopped] == ["plan"]
    assert views[-1].state == "stopped"


async def test_cards_are_open_while_running_and_collapse_when_they_end(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    import planner_chat as chat

    _run_scripted(monkeypatch, wire, developer=False)
    await chat.handle_idea("An idea about adversarial robustness of probes")
    cards = [d for d in wire.first_sends() if d["type"] == "tool" and d["parentId"] is None]
    assert cards and all(d["defaultOpen"] and d["autoCollapse"] for d in cards)
    assert all(not d["end"] for d in cards)  # sent without an end: running, open
    ended = {d["id"] for k, d in wire.events if k == "update" and d["end"]}
    assert {d["id"] for d in cards} <= ended  # each one ends (Chainlit collapses it)


async def test_a_failed_run_closes_its_card_as_something_went_wrong(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    import planner_chat as chat

    _run_scripted(monkeypatch, wire, developer=False)
    sinks: list[Any] = []
    monkeypatch.setattr(chat, "wiring_factory", lambda s, p, sink, staged=None: sinks.append(sink))

    async def failing(settings: Any, idea: str, *, wiring_factory: Any, **kw: Any) -> Any:
        wiring_factory(settings, None)
        wire.loop = asyncio.get_running_loop()
        await asyncio.to_thread(sinks[0].step_started, "judge", "x", None)
        raise RuntimeError("boom: secret-content")

    monkeypatch.setattr(chat, "run_planner", failing)
    await chat.handle_idea("An idea about adversarial robustness of probes")
    last = [d for k, d in wire.events if d["type"] == "tool"][-1]
    assert last["name"] == "Something went wrong" and last["end"] and last["isError"]
    assert "secret-content" not in last["output"]
    assert "- not finished: Judging novelty" in last["output"]


async def test_a_gate_with_a_verdict_reaches_the_search_title_without_the_verdict(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    import planner_chat as chat
    from contract_factories import assessment

    _run_scripted(monkeypatch, wire, developer=False)
    orig = chat.build_gate1_view
    monkeypatch.setattr(
        chat,
        "build_gate1_view",
        lambda request: orig(request.model_copy(update={"assessment": assessment()})),
    )
    await chat.handle_idea("An idea about adversarial robustness of probes")
    latest: dict[str, dict[str, Any]] = {}
    for _k, d in wire.events:
        latest[d["id"]] = d
    titles = [latest[r["id"]]["name"] for r in wire.roots() if r["type"] == "tool"]
    assert "Literature search - 3 rounds - 27 papers" in titles
    assert not [t for t in titles if "partially" in t.lower() or "verdict" in t.lower()]


async def test_the_live_title_has_the_round_total_and_no_worker_id(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    import planner_chat as chat

    _run_scripted(monkeypatch, wire, developer=False)
    await chat.handle_idea("An idea about adversarial robustness of probes")
    names = {d["name"] for _k, d in wire.events if d["type"] == "tool"}
    assert "Searching literature - round 2 of 3" in names
    assert not [n for n in names if "worker" in n]


async def test_show_panel_rides_on_the_newest_card_only(
    monkeypatch: pytest.MonkeyPatch, wire: Wire
) -> None:
    import chainlit as cl
    import planner_chat as chat

    added: list[tuple[str, str]] = []  # (action id, for_id)
    removed: list[str] = []

    async def emit(self: Any, event: str, data: Any) -> None:
        if event == "action":
            added.append((data["id"], data["forId"]))
        elif event == "remove_action":
            removed.append(data["id"])

    from chainlit.emitter import BaseChainlitEmitter

    monkeypatch.setattr(BaseChainlitEmitter, "emit", emit)
    _run_scripted(monkeypatch, wire, developer=False)
    await chat.handle_idea("An idea about adversarial robustness of probes")
    card_ids = [r["id"] for r in wire.roots() if r["type"] == "tool"]
    on_cards = [(a, f) for a, f in added if f in card_ids]
    assert [f for _, f in on_cards] == card_ids  # one button per card, attached to the card
    assert {a for a, _ in on_cards} <= set(removed)  # every card button is removed again
    # at the run end exactly one "Show panel" is left: the one on the run-end message
    live = [(a, f) for a, f in added if a not in removed]
    assert len(live) == 1 and live[0][1] not in card_ids
    assert cl is not None
