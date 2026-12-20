"""ProgressSink with a fake layer: pairing, nesting, closing, threads; then the real graph."""

from __future__ import annotations

import asyncio
import importlib
import threading
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import pytest


def pr() -> Any:
    """progress_render, imported lazily: importing chainlit at collection time loads .env into
    os.environ before tests/sources builds its settings and changes their results."""
    return importlib.import_module("progress_render")


class FakeLayer:
    def __init__(self) -> None:
        self.log: list[tuple[Any, ...]] = []
        self.threads: set[str] = set()

    async def open(self, key: str, name: str, parent: str | None, lines: list[str]) -> None:
        self.log.append(("open", key, name, parent, list(lines)))

    async def close(
        self, key: str, lines: list[str], error: bool = False, title: str | None = None
    ) -> None:
        self.log.append(("close", key, list(lines), error))

    def names(self) -> list[str]:
        return [e[2] for e in self.log if e[0] == "open"]

    def open_of(self, name: str) -> tuple[Any, ...]:
        return next(e for e in self.log if e[0] == "open" and e[2] == name)

    def closes(self, key: str) -> list[tuple[Any, ...]]:
        return [e for e in self.log if e[0] == "close" and e[1] == key]


def run_inline(coro: Coroutine[Any, Any, None]) -> None:
    """Private loop per call: asyncio.run would reset the global event loop policy state."""
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(coro)
    finally:
        loop.close()


def sink_and_layer() -> tuple[Any, FakeLayer]:
    layer = FakeLayer()
    return pr().ProgressSink(layer, run_inline), layer


def test_start_finish_pairing_shows_whitelisted_fields() -> None:
    sink, layer = sink_and_layer()
    sink.step_started("gate1", "Gate 1", {"pivots_left": 2, "plan": {"idea": "SECRET"}})
    sink.step_finished("gate1", {"action": "continue", "note": "SECRET"})
    [opened] = [e for e in layer.log if e[0] == "open"]
    assert opened[2] == "Gate 1" and opened[4] == ["- pivots left: 2"]
    [closed] = layer.closes(opened[1])
    assert closed[2] == ["- pivots left: 2", "- action: continue"]
    assert "SECRET" not in str(layer.log)


def test_finish_without_start_is_shown_as_one_closed_step() -> None:
    sink, layer = sink_and_layer()
    sink.step_finished("build_judge_context", {"papers": 3, "passages": 5}, {"retrieved_papers": 9})
    assert layer.names() == ["Judge context"]
    assert [e[0] for e in layer.log] == ["open", "close"]


def test_literature_children_nest_under_one_group_closed_after_last_round() -> None:
    sink, layer = sink_and_layer()
    sink.step_started("literature_worker:q1", "x", {"sub_question": "SECRET"})
    sink.tool_result("search_arxiv", {"query": "<b>q</b>"}, {"papers": 2, "passages": 1})
    sink.step_finished("literature_worker:q1", {"papers": 2, "passages": 1}, {"tool_calls": 1})
    sink.step_finished("merge", {"papers": 2, "passages": 1}, {"rounds": 1})
    sink.step_started("literature_round", "x", None)
    sink.step_finished("literature_round", {"another_round": True, "reason": "continue"}, {})
    group = layer.open_of("Literature search")
    assert group[3] is None
    assert layer.closes(group[1]) == []  # another round: group stays open
    worker, tool, merge = (
        layer.open_of(n) for n in ("Literature worker q1", "Search arxiv", "Merge results")
    )
    assert worker[3] == merge[3] == group[1]
    assert tool[3] == worker[1]  # a tool call sits under its worker
    sink.step_started("literature_worker:q2", "x", None)  # second round reuses the group
    assert [e for e in layer.log if e[0] == "open" and e[2] == "Literature search"] == [group]
    sink.step_finished("literature_worker:q2", {"papers": 0, "passages": 0}, {})
    sink.step_started("literature_round", "x", None)
    sink.step_finished("literature_round", {"another_round": False, "reason": "saturated"}, {})
    assert len(layer.closes(group[1])) == 1
    assert "SECRET" not in str(layer.log) and "<b>" not in str(layer.log)


def test_unfinished_steps_are_closed_with_stopped_at_run_end() -> None:
    sink, layer = sink_and_layer()
    sink.step_started("literature_worker:q1", "x", None)
    sink.step_started("judge", "x", {"papers": 1, "passages": 2})
    run_inline(sink.close_all())
    closes = [e for e in layer.log if e[0] == "close"]
    assert len(closes) == 3  # judge, worker, group
    assert all(e[2][-1] == pr().STOPPED for e in closes)
    run_inline(sink.close_all())  # idempotent
    assert len([e for e in layer.log if e[0] == "close"]) == 3


def test_suspend_closes_open_steps_before_a_gate() -> None:
    sink, layer = sink_and_layer()
    sink.step_started("gate1", "Gate 1", {"pivots_left": 1})
    run_inline(sink.suspend())
    [closed] = [e for e in layer.log if e[0] == "close"]
    assert closed[2] == ["- pivots left: 1", pr().WAITING]
    sink.step_started("gate1", "Gate 1", {"pivots_left": 1})  # replay after resume
    sink.step_finished("gate1", {"action": "stop"})
    assert layer.names() == ["Gate 1", "Gate 1"]
    assert len([e for e in layer.log if e[0] == "close"]) == 2


def test_unknown_step_and_tool_error_never_crash() -> None:
    sink, layer = sink_and_layer()
    sink.step_started("mystery", "Mystery", {"x": "SECRET"})
    sink.step_finished("mystery", "SECRET", {"y": 1})
    sink.tool_result(
        "search_arxiv", {"query": "q"}, {"error": {"kind": "http", "message": "SECRET"}}
    )
    assert layer.names() == ["mystery", "Search arxiv"]
    assert "SECRET" not in str(layer.log)
    assert layer.log[-1][3] is True  # tool step marked as error


def test_rendering_failure_does_not_break_the_run(caplog: pytest.LogCaptureFixture) -> None:
    def boom(coro: Coroutine[Any, Any, None]) -> None:
        coro.close()
        raise RuntimeError("ui down")

    sink = pr().ProgressSink(FakeLayer(), boom)
    sink.step_started("gate1", "Gate 1", None)
    sink.step_finished("gate1", None)  # no exception


async def test_calls_from_worker_threads_are_scheduled_on_the_loop() -> None:
    loop = asyncio.get_running_loop()
    layer = FakeLayer()
    seen: list[str] = []

    def run_sync(coro: Coroutine[Any, Any, None]) -> None:
        seen.append(threading.current_thread().name)
        asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=5)

    sink = pr().ProgressSink(layer, run_sync)

    def worker(n: int) -> None:
        sid = f"literature_worker:q{n}"
        sink.step_started(sid, "x", None)
        sink.tool_result("search_arxiv", {"query": f"q{n}"}, {"papers": n})
        sink.step_finished(sid, {"papers": n, "passages": 0}, {})

    await asyncio.gather(*(asyncio.to_thread(worker, n) for n in (1, 2, 3)))
    assert seen and threading.current_thread().name not in seen
    group = layer.open_of("Literature search")
    for n in (1, 2, 3):  # every worker and its tool call under its own parents
        w = layer.open_of(f"Literature worker q{n}")
        assert w[3] == group[1]
    tools = [e for e in layer.log if e[0] == "open" and e[2] == "Search arxiv"]
    worker_keys = {layer.open_of(f"Literature worker q{n}")[1] for n in (1, 2, 3)}
    assert {t[3] for t in tools} == worker_keys  # each tool call under the worker of its thread
    assert layer.log.index(group) < min(
        layer.log.index(layer.open_of(f"Literature worker q{n}")) for n in (1, 2, 3)
    )
    await sink.close_all()
    assert len([e for e in layer.log if e[0] == "close"]) == len(
        [e for e in layer.log if e[0] == "open"]
    )


def test_sinks_do_not_share_state() -> None:
    a, la = sink_and_layer()
    b, lb = sink_and_layer()
    a.step_started("judge", "x", None)
    run_inline(b.close_all())
    assert lb.log == [] and la.log


# ---------------------------------------------------------------------- real graph


def test_real_graph_up_to_gate_1_shows_planner_then_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).parent.parent / "planner"))
    pf = importlib.import_module("planner_fakes")
    f = importlib.import_module("contract_factories")
    from pydantic import SecretStr

    from mlsec_planner.agent.planner.builder import build_graph, initial_state
    from mlsec_planner.agent.planner.checkpoint import make_checkpointer
    from mlsec_planner.agent.planner.deps import (
        BudgetGuardDeps,
        CriticDeps,
        DesignerDeps,
        Gate1Deps,
        Gate2Deps,
        GraphDeps,
        JudgeContextDeps,
        JudgeDeps,
        LiteratureWorkerDeps,
        MergeDeps,
        PlannerDeps,
        WriterDeps,
    )
    from mlsec_planner.config import Settings

    base = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]
    # Path up to Gate 1 only: pin the designer branch off, independent of settings.yaml.
    settings = base.model_copy(
        update={"planner": base.planner.model_copy(update={"design_enabled": False})}
    )
    sink, layer = sink_and_layer()
    planner, _ = pf.llm_deps([pf.structured_reply(f.plan_out())])
    unused, _ = pf.llm_deps([])
    unused_tools, _ = pf.tool_llm_deps([])
    saver = make_checkpointer(tmp_path / "c.sqlite")
    deps = GraphDeps(
        planner=PlannerDeps(settings, planner, sink, prompts=pf.PROMPTS),
        gate1=Gate1Deps(sink),
        literature_worker=LiteratureWorkerDeps(
            settings, unused_tools, [], sink, prompts=pf.PROMPTS
        ),
        merge=MergeDeps(settings, sink),
        judge_context=JudgeContextDeps(settings, sink),
        judge=JudgeDeps(settings, unused, sink, prompts=pf.PROMPTS),
        designer=DesignerDeps(settings, unused, sink),
        critic=CriticDeps(settings, unused, sink),
        gate2=Gate2Deps(sink),
        writer=WriterDeps(settings, sink),
        budget_guard=BudgetGuardDeps(settings, sink, unused_tools, unused, prompts=pf.PROMPTS),
        checkpointer=saver,
    )
    try:
        graph = build_graph(deps)
        state = initial_state(settings, run_id="run-1", idea="SECRET-IDEA text", budget_usd=0.1)
        result = graph.invoke(state, {"configurable": {"thread_id": "t"}})
        assert "__interrupt__" in result
        assert layer.names() == ["Planner", "Gate 1"]
        run_inline(sink.suspend())
        closes = [e for e in layer.log if e[0] == "close"]
        assert [e[1].split("#")[0] for e in closes] == ["planner", "gate1"]
        assert closes[-1][2][-1] == pr().WAITING
        assert "SECRET-IDEA" not in str(layer.log)
    finally:
        saver.conn.close()


def test_chainlit_layer_sets_parent_and_output(monkeypatch: pytest.MonkeyPatch) -> None:
    progress_render = pr()
    made: list[Any] = []

    class FakeStep:
        def __init__(self, name: str, type: str, parent_id: str | None, show_input: bool) -> None:
            self.name, self.parent_id, self.id = name, parent_id, f"id{len(made)}"
            self.output, self.is_error, self.events = "", False, []
            made.append(self)

        async def send(self) -> None:
            self.events.append("send")

        async def update(self) -> None:
            self.events.append("update")

    monkeypatch.setattr(progress_render.cl, "Step", FakeStep)
    layer = progress_render.ChainlitLayer()

    async def go() -> None:
        await layer.open("g", "Group", None, [])
        await layer.open("c", "Child", "g", ["- papers: 1"])
        await layer.close("c", ["- papers: 1", "- done"], error=True)
        await layer.close("c", [])  # unknown key: ignored
        await layer.close("g", [])

    run_inline(go())
    group, child = made
    assert child.parent_id == group.id and group.parent_id is None
    assert child.output == "- papers: 1\n- done" and child.is_error
    assert child.events == ["send", "update"] and group.events == ["send", "update"]


# ------------------------------------------------------------------ milestones, quiet layer


class MilestoneLog:
    def __init__(self) -> None:
        self.texts: list[str] = []
        self.status: list[tuple[str, str, bool]] = []

    async def notify(self, text: str) -> None:
        self.texts.append(text)

    async def show(self, text: str, state: str, move: bool) -> None:
        self.status.append((text, state, move))


def milestone_sink() -> tuple[Any, MilestoneLog]:
    log = MilestoneLog()
    return pr().ProgressSink(pr().QuietLayer(), run_inline, log, log.notify), log


def test_search_finished_milestone_with_typed_counts_and_status_moves_below() -> None:
    sink, log = milestone_sink()
    sink.step_started("literature_worker:q1", "x", None)
    sink.step_finished("merge", {"papers": 27, "passages": 3}, {})
    sink.step_finished(
        "literature_round",
        {"another_round": True, "reason": "continue"},
        {"max_rounds": 3},
    )
    assert log.texts == []  # another round follows: not finished yet
    sink.step_finished("literature_round", {"another_round": False, "reason": "saturated"}, {})
    assert log.texts == ["Search finished: 2 rounds, 27 papers."]
    assert log.status[-1][2] is True and log.status[-1][1] == "running"  # moved below it


def test_verdict_milestone_once_at_designer_start_and_not_again_from_the_handler() -> None:
    sink, log = milestone_sink()
    sink.step_finished("judge", "Partially done", {})
    sink.step_started("designer", "x", None)
    sink.step_started("designer", "x", None)  # a revision: not said twice
    assert log.texts == ["Verdict: Partially done."]
    run_inline(sink.say_verdict("Partially done"))
    assert log.texts == ["Verdict: Partially done."]


def test_verdict_milestone_from_the_handler_blocks_the_designer_one() -> None:
    sink, log = milestone_sink()
    run_inline(sink.say_verdict("Already done"))
    sink.step_finished("judge", "Already done", {})
    sink.step_started("designer", "x", None)
    assert log.texts == ["Verdict: Already done."]


def test_a_junk_judge_output_gives_no_milestone() -> None:
    sink, log = milestone_sink()
    sink.step_finished("judge", "Novel idea! <script>", {})
    sink.step_started("designer", "x", None)
    assert log.texts == []


def test_no_notify_means_no_milestones_and_a_failing_notify_is_contained() -> None:
    sink, _layer = sink_and_layer()
    sink.step_finished("literature_round", {"another_round": False}, {})
    run_inline(sink.say("x"))  # no notify: nothing happens

    async def boom(text: str) -> None:
        raise RuntimeError("down")

    failing = pr().ProgressSink(pr().QuietLayer(), run_inline, None, boom)
    run_inline(failing.say("x"))  # logged, not raised
    failing.step_finished("literature_round", {"another_round": False}, {})


def test_quiet_layer_shows_no_rows_but_keeps_status_counters_and_replay_miss() -> None:
    from mlsec_planner.events import FAILURE_KEY, FAILURE_REPLAY_MISS

    sink, log = milestone_sink()
    sink.step_started("literature_worker:q1", "x", None)
    sink.tool_result("search_arxiv", {"query": "q"}, {"papers": 1})
    sink.step_finished("literature_worker:q1", {"papers": 1}, {})
    sink.step_started("judge", "x", None)
    assert [s[0] for s in log.status][-1] == "Judging novelty"
    sink.step_finished("judge", None, {FAILURE_KEY: FAILURE_REPLAY_MISS})
    assert sink.replay_miss_seen and sink.replay_miss_step == "judge"
    run_inline(sink.close_all())
    assert log.status[-1][0] == "Stopped before it finished."


def test_suspend_runs_before_then_shows_waiting_below_it() -> None:
    sink, log = milestone_sink()
    sink.step_started("planner", "x", None)
    order: list[str] = []

    async def before() -> None:
        order.append(f"before (status calls so far: {len(log.status)})")

    n = len(log.status)
    run_inline(sink.suspend(before))
    assert order == [f"before (status calls so far: {n})"]
    assert log.status[-1] == ("Waiting for your decision.", "waiting", True)

    async def failing() -> None:
        raise RuntimeError("copy failed")

    run_inline(sink.suspend(failing))  # contained: the gate must still be asked
    assert log.status[-1][1] == "waiting"


# ------------------------------------------------------------------ preparing (setup status)


def test_preparing_shows_a_running_status_at_once_and_the_first_step_replaces_it() -> None:
    from progress_model import PREPARING

    sink, log = milestone_sink()
    sink.preparing(PREPARING)
    assert log.status[-1][:2] == (PREPARING, "running")
    sink.step_started("planner", "Planner", None)
    assert log.status[-1][0] == "Planning the research" and log.status[-1][1] == "running"


def test_preparing_after_close_all_does_nothing() -> None:
    sink, log = milestone_sink()
    run_inline(sink.close_all())
    before = list(log.status)
    sink.preparing("Loading the paper index")
    assert log.status == before


def test_wiring_factory_shows_the_setup_status_before_loading_the_index(monkeypatch) -> None:
    import planner_chat as chat
    from progress_model import PREPARING

    order: list[str] = []

    class Sink:
        def preparing(self, text: str) -> None:
            order.append(text)

    monkeypatch.setattr(chat.RetrievalDeps, "from_settings", lambda s: order.append("index"))
    monkeypatch.setattr(chat, "build_graph_deps", lambda *a, **k: order.append("deps") or "w")
    assert chat.wiring_factory("s", "p", Sink()) == "w"  # type: ignore[arg-type]
    assert order == [PREPARING, "index", "deps"]
