"""Gate 1 (interrupt/resume), routing around it, the writer and the compiled graph.

Runs under LANGGRAPH_STRICT_MSGPACK=true (tests/conftest.py) with the SQLite checkpointer
from checkpoint.make_checkpointer, so every interrupt payload and resume value goes
through the allow-listed serializer.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import contract_factories as f
import planner_fakes as pf
import pytest
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import SecretStr

from mlsec_planner.agent.planner import nodes, routing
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
from mlsec_planner.contracts import (
    MAX_PIVOTS,
    Gate1Decision,
    Gate1Request,
    PlannerState,
    ResearchReport,
    RunStatus,
    Verdict,
)
from mlsec_planner.events import NullSink, RecordingSink

_SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]
# These tests are about the path before design; they must not inherit design_enabled from
# config/settings.yaml (spec 2026-12-15-tests-design-enabled).
SETTINGS = _SETTINGS.model_copy(
    update={"planner": _SETTINGS.planner.model_copy(update={"design_enabled": False})}
)
IDEA = "Does Gen-LRA work against TVAE trained on Adult?"
SINK = NullSink()


def config(thread: str = "t1") -> dict[str, Any]:
    return {"configurable": {"thread_id": thread}}


def graph_deps(planner_steps: list[Any], checkpointer: SqliteSaver | None) -> GraphDeps:
    """Only the planner has scripted replies; any other LLM call fails the test."""
    planner, _ = pf.llm_deps(planner_steps)
    unused, _ = pf.llm_deps([])
    unused_tools, _ = pf.tool_llm_deps([])
    return GraphDeps(
        planner=PlannerDeps(SETTINGS, planner, SINK, prompts=pf.PROMPTS),
        gate1=Gate1Deps(SINK),
        literature_worker=LiteratureWorkerDeps(
            SETTINGS, unused_tools, [], SINK, prompts=pf.PROMPTS
        ),
        merge=MergeDeps(SETTINGS, SINK),
        judge_context=JudgeContextDeps(SETTINGS, SINK),
        judge=JudgeDeps(SETTINGS, unused, SINK, prompts=pf.PROMPTS),
        designer=DesignerDeps(SETTINGS, unused, SINK),
        critic=CriticDeps(SETTINGS, unused, SINK),
        gate2=Gate2Deps(SINK),
        writer=WriterDeps(SETTINGS, SINK),
        budget_guard=BudgetGuardDeps(SETTINGS, SINK, unused_tools, unused, prompts=pf.PROMPTS),
        checkpointer=checkpointer,
    )


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "checkpoints.sqlite"


def start(db: Path, planner_steps: list[Any], thread: str = "t1") -> tuple[Any, dict[str, Any]]:
    saver = make_checkpointer(db)
    graph = build_graph(graph_deps(planner_steps, saver))
    state = initial_state(SETTINGS, run_id="run-1", idea=IDEA, budget_usd=0.1)
    return graph, graph.invoke(state, config(thread))


def interrupt_value(result: dict[str, Any]) -> Any:
    [intr] = result["__interrupt__"]
    return intr.value


# --------------------------------------------------------------------------- full graph


def test_interrupt_resume_round_trip_through_sqlite(db: Path) -> None:
    """Planner -> Gate 1 interrupt; resume from a NEW checkpointer on the same file."""
    graph, result = start(db, [pf.structured_reply(f.plan_out())])
    request = interrupt_value(result)
    assert isinstance(request, Gate1Request)
    assert (request.assessment, request.pivots_left, request.error) == (None, MAX_PIVOTS, None)
    assert request.plan.plan == f.plan_out()
    assert graph.get_state(config()).next == ("gate1",)
    graph.checkpointer.conn.close()

    reopened = make_checkpointer(db)  # what a restarted app does
    graph2 = build_graph(graph_deps([], reopened))
    pending = graph2.get_state(config())
    assert pending.next == ("gate1",)
    assert isinstance(pending.tasks[0].interrupts[0].value, Gate1Request)  # deserialised type

    final = graph2.invoke(Command(resume=Gate1Decision(action="stop")), config())
    assert final["status"] == RunStatus.STOPPED_BY_USER
    report = final["report"]
    assert isinstance(report, ResearchReport)
    assert report.status == RunStatus.STOPPED_BY_USER
    assert len(report.plans) == 1
    assert report.n_llm_calls == 1
    assert graph2.get_state(config()).next == ()
    reopened.conn.close()


def test_refine_at_first_gate_replans_without_pivot(db: Path) -> None:
    second = f.plan_out(restated_idea="A narrower version of the Gen-LRA idea on Adult.")
    graph, result = start(db, [pf.structured_reply(f.plan_out()), pf.structured_reply(second)])
    refine = Gate1Decision(action="refine", refined_idea="Only the TVAE generator, Adult")
    result = graph.invoke(Command(resume=refine), config())
    request = interrupt_value(result)
    assert request.plan.plan == second
    assert request.plan.pivot == 0
    assert request.pivots_left == MAX_PIVOTS  # a re-plan before any verdict is not a pivot
    state = graph.get_state(config()).values
    assert state["pivots"] == 0
    assert len(state["plans"]) == 2
    assert len(state["llm_calls"]) == 2
    graph.checkpointer.conn.close()


def test_planner_out_of_budget_goes_to_writer(db: Path) -> None:
    saver = make_checkpointer(db)
    graph = build_graph(graph_deps([pf.structured_reply(f.plan_out())], saver))
    state = initial_state(SETTINGS, run_id="run-1", idea=IDEA, budget_usd=1e-6)
    final = graph.invoke(state, config())
    assert "__interrupt__" not in final
    assert final["status"] == RunStatus.BUDGET_EXHAUSTED
    assert final["report"].warnings == ["Run budget exhausted: this is a partial report."]
    assert final["report"].plans == []
    saver.conn.close()


def test_build_graph_requires_a_checkpointer() -> None:
    with pytest.raises(ValueError, match="checkpointer"):
        build_graph(graph_deps([], None))


def test_initial_state_budget_is_capped_by_settings() -> None:
    cap = SETTINGS.planner.run_budget_usd
    assert initial_state(SETTINGS, run_id="r", idea=IDEA)["budget_usd"] == cap
    with pytest.raises(ValueError):
        initial_state(SETTINGS, run_id="r", idea=IDEA, budget_usd=cap + 0.01)
    with pytest.raises(ValueError):
        initial_state(SETTINGS, run_id="r", idea=IDEA, budget_usd=0)


# --------------------------------------------------------------------------- gate1 node


def already_done(pivot: int) -> Any:
    return f.assessment(pivot=pivot, judgement=f.novelty_out(verdict=Verdict.ALREADY_DONE))


def gate_state(pivots: int = 0, verdict: bool = False, **over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "run_id": "run-1",
        "idea": IDEA,
        "budget_usd": 0.1,
        "pivots": pivots,
        "plans": [f.research_plan(pivot=pivots)],
        "llm_calls": [],
        "status": RunStatus.RUNNING,
    }
    if verdict:
        data["assessment"] = already_done(pivots)
    return data | over


class Gate:
    """Gate 1 alone in a graph (START -> gate1 -> END) on the SQLite checkpointer."""

    def __init__(self, db: Path, state: dict[str, Any]) -> None:
        self.saver = make_checkpointer(db)
        self.sink = RecordingSink()
        g = StateGraph(PlannerState)
        g.add_node("gate1", lambda s: nodes.gate1_node(s, Gate1Deps(self.sink)))
        g.add_edge(START, "gate1")
        g.add_edge("gate1", END)
        self.graph = g.compile(checkpointer=self.saver)
        self.request: Gate1Request = interrupt_value(self.graph.invoke(state, config()))

    def resume(self, value: Any) -> dict[str, Any]:
        result = self.graph.invoke(Command(resume=value), config())
        if "__interrupt__" in result:
            self.request = interrupt_value(result)
        return result

    def close(self) -> None:
        self.saver.conn.close()


def test_request_after_verdict_carries_assessment(db: Path) -> None:
    gate = Gate(db, gate_state(pivots=1, verdict=True))
    assert gate.request.assessment == already_done(1)
    assert gate.request.pivots_left == MAX_PIVOTS - 1
    gate.close()


def test_older_pivots_assessment_is_not_shown(db: Path) -> None:
    gate = Gate(db, gate_state(pivots=1, assessment=already_done(0)))
    assert gate.request.assessment is None
    gate.close()


def test_continue_with_edited_plan_replaces_plan_and_topic(db: Path) -> None:
    gate = Gate(db, gate_state())
    edited = f.plan_out(topic="differential_privacy")
    out = gate.resume(Gate1Decision(action="continue", edited_plan=edited))
    assert out["plans"][-1].plan == edited
    assert out["plans"][-1].plan.topic == "differential_privacy"
    assert out["plans"][-1].pivot == 0
    assert out["pivots"] == 0
    assert routing.after_gate1(out) == "literature_worker"
    gate.close()


def test_refine_after_verdict_counts_a_pivot(db: Path) -> None:
    gate = Gate(db, gate_state(pivots=0, verdict=True))
    out = gate.resume(Gate1Decision(action="refine", refined_idea="Gen-LRA against CTGAN"))
    assert out["pivots"] == 1
    assert routing.after_gate1(out) == "planner"
    gate.close()


def test_refine_with_no_pivots_left_reinterrupts_with_error(db: Path) -> None:
    gate = Gate(db, gate_state(pivots=MAX_PIVOTS, verdict=True))
    assert gate.request.pivots_left == 0
    result = gate.resume(Gate1Decision(action="refine", refined_idea="Yet another angle"))
    assert "__interrupt__" in result
    assert gate.request.error == nodes.NO_PIVOTS_LEFT
    assert gate.request.assessment == already_done(MAX_PIVOTS)  # same request otherwise
    out = gate.resume(Gate1Decision(action="continue"))
    assert out["gate1"].action == "continue"
    assert out["pivots"] == MAX_PIVOTS
    assert routing.after_gate1(out) == "writer"  # design anyway: writer until designer exists
    gate.close()


def test_refine_at_first_gate_with_no_pivots_left_is_allowed(db: Path) -> None:
    """No verdict yet for this plan: refine is a re-plan, not a pivot."""
    gate = Gate(db, gate_state(pivots=MAX_PIVOTS))
    out = gate.resume(Gate1Decision(action="refine", refined_idea="Narrow it to one dataset"))
    assert out["gate1"].action == "refine"
    assert out["pivots"] == MAX_PIVOTS
    gate.close()


@pytest.mark.parametrize(
    "bad",
    [
        {"action": "approve"},
        {"action": "refine"},  # refine needs content
        {"action": "continue", "note": "x" * 2000},
        "continue",
        {"action": "continue", "sk-TOPSECRET-key": 1},
        {"action": "continue", "note": "ok", "sk-TOPSECRET-key": 1},
        42,  # Command(resume=None) is LangGraph's "no resume value": never reaches us
    ],
)
def test_invalid_resume_value_reinterrupts_with_error(db: Path, bad: Any) -> None:
    gate = Gate(db, gate_state())
    result = gate.resume(bad)
    assert "__interrupt__" in result
    assert gate.request.error is not None
    assert gate.request.error.startswith("Invalid Gate 1 decision")
    assert len(gate.request.error) <= 500
    if isinstance(bad, dict) and "note" in bad:
        assert "xxxx" not in gate.request.error  # never echoes the submitted value
    assert "TOPSECRET" not in gate.request.error
    out = gate.resume({"action": "stop"})  # a plain dict is accepted when valid
    assert out["status"] == RunStatus.STOPPED_BY_USER
    gate.close()


def test_error_is_cleared_on_the_next_gate_visit(db: Path) -> None:
    """The error belongs to one rejected resume value, not to the run."""
    graph, _ = start(db, [pf.structured_reply(f.plan_out()), pf.structured_reply(f.plan_out())])
    rejected = graph.invoke(Command(resume={"action": "nope"}), config())
    assert interrupt_value(rejected).error is not None
    refine = Gate1Decision(action="refine", refined_idea="Only the TVAE generator, Adult")
    again = graph.invoke(Command(resume=refine), config())  # -> planner -> gate1
    assert interrupt_value(again).error is None
    graph.checkpointer.conn.close()


# --------------------------------------------------------------------------- routing


def test_after_planner() -> None:
    assert routing.after_planner(gate_state()) == "gate1"
    assert routing.after_planner(gate_state(plans=[])) == "writer"
    failed = gate_state(status=RunStatus.BUDGET_EXHAUSTED)
    assert routing.after_planner(failed) == "writer"


@pytest.mark.parametrize(
    ("verdict", "expected"),
    [
        (Verdict.ALREADY_DONE, "gate1"),
        (Verdict.PARTIALLY_DONE, "writer"),
        (Verdict.NO_PRIOR_WORK_FOUND, "writer"),
    ],
)
def test_after_judge(verdict: Verdict, expected: str) -> None:
    judgement = (
        f.novelty_out(verdict=verdict, closest_work=[])
        if verdict == Verdict.NO_PRIOR_WORK_FOUND
        else f.novelty_out(verdict=verdict)
    )
    state = gate_state(assessment=f.assessment(pivot=0, judgement=judgement))
    assert routing.after_judge(state) == expected


def test_after_judge_with_no_pivots_left_still_goes_to_gate1() -> None:
    assert routing.after_judge(gate_state(pivots=MAX_PIVOTS, verdict=True)) == "gate1"


def test_after_judge_without_assessment_or_when_stopped() -> None:
    assert routing.after_judge(gate_state()) == "writer"
    stopped = gate_state(verdict=True, status=RunStatus.FAILED)
    assert routing.after_judge(stopped) == "writer"


def test_after_gate1_stop_and_missing_decision() -> None:
    assert routing.after_gate1(gate_state(gate1=Gate1Decision(action="stop"))) == "writer"
    assert routing.after_gate1(gate_state()) == "writer"


# --------------------------------------------------------------------------- writer


def test_writer_completes_a_running_run() -> None:
    state = gate_state(
        verdict=True,
        llm_calls=[f.llm_call(usd=0.01), f.llm_call(usd=0.02)],
    )
    out = nodes.writer_node(state, WriterDeps(SETTINGS, SINK))
    report = out["report"]
    assert out["status"] == report.status == RunStatus.COMPLETED
    assert report.cost_usd == pytest.approx(0.03)
    assert report.n_llm_calls == 2
    assert report.assessment == already_done(0)
    assert report.warnings == []


@pytest.mark.parametrize("status", [RunStatus.FAILED, RunStatus.STOPPED_BY_USER])
def test_writer_keeps_a_final_status(status: RunStatus) -> None:
    out = nodes.writer_node(gate_state(status=status), WriterDeps(SETTINGS, SINK))
    assert out["status"] == out["report"].status == status
