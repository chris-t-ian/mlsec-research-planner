"""Graph assembly.

Target: Planner -> Gate 1 -> literature workers (Send fan-out, max 3) -> merge -> judge
context -> judge -> designer -> critic -> Gate 2 -> writer, with budget_guard before each
phase. This session wires Planner -> Gate 1 -> budget_literature -> workers -> merge ->
judge context -> budget_judge -> judge -> writer. With planner.design_enabled: judge ->
budget_design -> designer -> critic (interim code stand-in, no findings) -> Gate 2 ->
budget_design (revise) | writer.
With planner.targeted_search_enabled and GraphDeps.targeted_search: a PARTIALLY_DONE verdict
with uncovered dimension "target" and grounded target terms goes judge -> targeted_search ->
(new passages) budget_judge_2 -> judge_2 -> the normal routing after the judge.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from mlsec_planner.agent.planner import nodes, routing, targeted_search
from mlsec_planner.agent.planner.deps import GraphDeps
from mlsec_planner.agent.planner.views import current_assessment, is_running
from mlsec_planner.config import Settings
from mlsec_planner.contracts import PlannerState, RunStatus


def _after_gate1(state: PlannerState) -> str:
    target = routing.after_gate1(state)
    return "budget_literature" if target == "literature_worker" else target


def _after_gate1_design(state: PlannerState) -> str:
    """Design enabled: "continue" at Gate 1 after an assessment (ALREADY_DONE: "design
    anyway") goes to the designer. routing.after_gate1 says "writer" for that case; stop,
    refine and a run that is no longer running are not touched."""
    target = _after_gate1(state)
    decision = state.get("gate1")
    if (
        target == "writer"
        and decision is not None
        and decision.action == "continue"
        and is_running(state)
        and current_assessment(state) is not None
    ):
        return "budget_design"
    return target


def _after_budget_judge(state: PlannerState) -> str:
    return "judge" if routing.after_budget_guard(state) == "continue" else "writer"


def _after_budget_judge_2(state: PlannerState) -> str:
    return "judge_2" if routing.after_budget_guard(state) == "continue" else "writer"


def _after_judge_design(state: PlannerState) -> str:
    """Design enabled: a run that is not ALREADY_DONE and has an assessment gets designed
    (after_judge sends it to the writer; the builder applies the flag). ALREADY_DONE goes to
    Gate 1 and is designed after "continue" (_after_gate1_design)."""
    target = routing.after_judge(state)
    if target == "writer" and is_running(state) and current_assessment(state) is not None:
        return "budget_design"
    return target


def _after_judge_targeted(state: PlannerState, inner: Callable[[PlannerState], str]) -> str:
    """Targeted search enabled: PARTIALLY_DONE with uncovered "target" and grounded target
    terms goes to the targeted search before the normal routing (`inner`)."""
    if is_running(state) and targeted_search.should_search(state):
        return "targeted_search"
    return inner(state)


def _after_budget_design(state: PlannerState) -> str:
    return "designer" if routing.after_budget_guard(state) == "continue" else "writer"


def _after_designer(state: PlannerState) -> str:
    """A design was made -> critic; a stop or failure -> writer."""
    return "critic" if is_running(state) and state.get("design") is not None else "writer"


def _after_gate2(state: PlannerState) -> str:
    """A revision goes through the budget guard again before the designer runs."""
    target = routing.after_gate2(state)
    return "budget_design" if target == "designer" else target


def _after_critic(state: PlannerState) -> str:
    """A design blocker with revisions left goes through the budget guard to the designer."""
    return "budget_design" if routing.after_critic(state) == "designer" else "gate2"


def build_graph(deps: GraphDeps) -> CompiledStateGraph[PlannerState, Any, Any, Any]:
    """Wire the nodes (each bound to its deps), the routing functions and worker_sends into
    a StateGraph(PlannerState) and compile it with deps.checkpointer.

    The checkpointer is required (Gate 1 interrupts) and must come from
    checkpoint.make_checkpointer, which carries the allow-listed serializer.
    """
    if deps.checkpointer is None:
        raise ValueError("build_graph needs a checkpointer (checkpoint.make_checkpointer)")
    g = StateGraph(PlannerState)
    guard = deps.budget_guard
    g.add_node("planner", partial(nodes.planner_node, deps=deps.planner))
    g.add_node("budget_literature", partial(nodes.budget_guard, deps=guard, phase="literature"))
    g.add_node("budget_judge", partial(nodes.budget_guard, deps=guard, phase="judge"))
    g.add_node("gate1", partial(nodes.gate1_node, deps=deps.gate1))
    g.add_node(
        "literature_worker",
        partial(nodes.literature_worker_node, deps=deps.literature_worker),
    )
    g.add_node("merge", partial(nodes.merge_node, deps=deps.merge))
    g.add_node(
        "build_judge_context",
        partial(nodes.build_judge_context, deps=deps.judge_context),
    )
    g.add_node("judge", partial(nodes.judge_node, deps=deps.judge))
    g.add_node("writer", partial(nodes.writer_node, deps=deps.writer))
    design = deps.designer.settings.planner.design_enabled
    if design and guard.designer_llm is None:
        raise ValueError("planner.design_enabled needs BudgetGuardDeps.designer_llm")
    if design:  # designer -> critic -> (designer | gate2) (D32, D34)
        g.add_node(
            "critic",
            partial(
                nodes.critic_node,
                deps=deps.critic,
                coefficients=deps.designer.estimate_coefficients,
            ),
        )
        g.add_node("gate2", partial(nodes.gate2_node, deps=deps.gate2))
        g.add_node("budget_design", partial(nodes.budget_guard, deps=guard, phase="design"))
        g.add_node("designer", partial(nodes.designer_node, deps=deps.designer))

    g.add_edge(START, "planner")
    g.add_conditional_edges("planner", routing.after_planner, ["gate1", "writer"])
    if design:
        g.add_conditional_edges(
            "gate1",
            _after_gate1_design,
            ["planner", "budget_literature", "budget_design", "writer"],
        )
    else:
        g.add_conditional_edges("gate1", _after_gate1, ["planner", "budget_literature", "writer"])
    max_tool_calls = deps.literature_worker.settings.planner.worker_max_tool_calls

    def after_budget_literature(state: PlannerState) -> str | list[Send]:
        if routing.after_budget_guard(state) == "writer":
            return "writer"
        return routing.worker_sends(state, max_tool_calls=max_tool_calls) or "writer"

    g.add_conditional_edges(
        "budget_literature", after_budget_literature, ["literature_worker", "writer"]
    )
    g.add_edge("literature_worker", "merge")
    max_rounds = deps.merge.settings.planner.max_lit_rounds

    def after_merge(state: PlannerState) -> str | list[Send]:
        """Saturation loop (A2.2). A stop for budget goes on to the judge context with what
        was found; it does not end the run (the judge's own guard decides about the judge)."""
        fits = is_running(state) and nodes.phase_fits(state, guard, "literature")[0]
        reason = routing.literature_stop_reason(state, max_rounds=max_rounds, budget_fits=fits)
        lit = state.get("literature")
        deps.merge.sink.step_started("literature_round", "Literature rounds", None)
        deps.merge.sink.step_finished(
            "literature_round",
            {"another_round": reason == "continue", "reason": reason},
            {
                "rounds": lit.rounds if lit else 0,
                "new_papers_last_round": lit.new_papers_last_round if lit else 0,
                "max_rounds": max_rounds,
            },
        )
        if reason != "continue":
            return "build_judge_context"
        return routing.worker_sends(state, max_tool_calls=max_tool_calls) or "build_judge_context"

    g.add_conditional_edges("merge", after_merge, ["literature_worker", "build_judge_context"])
    g.add_edge("build_judge_context", "budget_judge")
    g.add_conditional_edges("budget_judge", _after_budget_judge, ["judge", "writer"])
    after_judge: Callable[[PlannerState], str] = (
        _after_judge_design if design else routing.after_judge
    )
    after_judge_targets = ["gate1", "budget_design", "writer"] if design else ["gate1", "writer"]
    if deps.targeted_search is not None and deps.planner.settings.planner.targeted_search_enabled:
        g.add_node(
            "targeted_search",
            partial(
                targeted_search.targeted_search_node,
                deps=deps.targeted_search,
                route=after_judge,
            ),
            destinations=(targeted_search.SECOND_BUDGET_NODE, *after_judge_targets),
        )
        g.add_node(
            targeted_search.SECOND_BUDGET_NODE,
            partial(nodes.budget_guard, deps=guard, phase="judge"),
        )
        g.add_node("judge_2", partial(targeted_search.judge_second_pass_node, deps=deps.judge))
        g.add_conditional_edges(
            targeted_search.SECOND_BUDGET_NODE, _after_budget_judge_2, ["judge_2", "writer"]
        )
        g.add_conditional_edges("judge_2", after_judge, after_judge_targets)
        judge_router = partial(_after_judge_targeted, inner=after_judge)
        g.add_conditional_edges("judge", judge_router, ["targeted_search", *after_judge_targets])
    else:
        g.add_conditional_edges("judge", after_judge, after_judge_targets)
    if design:
        g.add_conditional_edges("budget_design", _after_budget_design, ["designer", "writer"])
        g.add_conditional_edges("designer", _after_designer, ["critic", "writer"])
        g.add_conditional_edges("critic", _after_critic, ["budget_design", "gate2"])
        g.add_conditional_edges("gate2", _after_gate2, ["budget_design", "writer"])
    g.add_edge("writer", END)
    return g.compile(checkpointer=deps.checkpointer)


def initial_state(
    settings: Settings,
    *,
    run_id: str,
    idea: str,
    budget_usd: float | None = None,
    demo_mode: bool = False,
) -> PlannerState:
    """Input of a new run. `budget_usd` defaults to planner.run_budget_usd and may not
    exceed it (that value is the per-run cap)."""
    cap = settings.planner.run_budget_usd
    budget = cap if budget_usd is None else budget_usd
    if not 0 < budget <= cap:
        raise ValueError(f"budget_usd must be in (0, {cap}] (planner.run_budget_usd)")
    return PlannerState(
        run_id=run_id,
        idea=idea,
        demo_mode=demo_mode,
        budget_usd=budget,
        plans=[],
        pivots=0,
        gate1=None,
        lit_round=0,
        findings=[],
        literature=None,
        judge_context=None,
        assessment=None,
        design=None,
        critic=None,
        revisions=0,
        gate2=None,
        llm_calls=[],
        errors=[],
        status=RunStatus.RUNNING,
        report=None,
    )
