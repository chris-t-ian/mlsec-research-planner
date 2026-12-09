"""Conditional-edge functions (skeletons). Each returns the name of the next node.

The fan-out to workers is not a routing decision on its own: when a router returns
"literature_worker", build_graph expands it with `worker_sends`.
"""

from __future__ import annotations

from typing import Literal

from langgraph.types import Send

from mlsec_planner.agent.planner.views import current_assessment, is_running
from mlsec_planner.contracts import (
    MAX_WORKERS,
    PlannerState,
    Verdict,
    WorkerTask,
    current_plan,
    spent_usd,
)


def after_planner(state: PlannerState) -> Literal["gate1", "writer"]:
    """A plan was made -> gate1; budget exhausted or LLM failure -> writer."""
    return "gate1" if is_running(state) and current_plan(state) is not None else "writer"


def after_gate1(
    state: PlannerState,
) -> Literal["planner", "literature_worker", "designer", "writer"]:
    """continue on the first pass -> literature_worker; continue after ALREADY_DONE ->
    designer (replication; until the designer exists: writer); refine -> planner; stop ->
    writer.
    """
    decision = state.get("gate1")
    if decision is None or decision.action == "stop" or not is_running(state):
        return "writer"
    if decision.action == "refine":
        return "planner"
    if current_assessment(state) is not None:
        return "writer"  # "design anyway": designer is next session's scope
    return "literature_worker"


def after_budget_guard(state: PlannerState) -> Literal["continue", "writer"]:
    """The phase fits -> continue with it; budget exhausted -> writer (partial report)."""
    return "continue" if is_running(state) else "writer"


def after_merge(state: PlannerState) -> Literal["literature_worker", "build_judge_context"]:
    """Another literature round while not saturated and rounds remain; else the judge."""
    raise NotImplementedError


def after_judge(state: PlannerState) -> Literal["gate1", "designer", "writer"]:
    """ALREADY_DONE -> gate1 (also with no pivots left: "continue" must stay reachable);
    PARTIALLY_DONE and NO_PRIOR_WORK_FOUND -> designer (until it exists: writer).
    No assessment, or a final status (budget, failure) -> writer.
    """
    assessment = current_assessment(state)
    if not is_running(state) or assessment is None:
        return "writer"
    if assessment.judgement.verdict == Verdict.ALREADY_DONE:
        return "gate1"
    return "writer"  # designer is next session's scope


def after_critic(state: PlannerState) -> Literal["designer", "gate2"]:
    """A design-targeted blocker with revisions left -> designer; else gate2. Assessment
    blockers never route (shown at Gate 2).
    """
    raise NotImplementedError


def after_gate2(state: PlannerState) -> Literal["designer", "writer"]:
    """revise -> designer; approve and stop -> writer."""
    raise NotImplementedError


def worker_sends(state: PlannerState, *, max_tool_calls: int) -> list[Send]:
    """One Send("literature_worker", WorkerTask) per sub-question of the current plan
    (at most MAX_WORKERS, enforced here whatever the plan holds), excluding the plan's
    avoid_paper_ids. `max_tool_calls` = planner.worker_max_tool_calls (bound by build_graph).

    Budget split: remaining = state["budget_usd"] - contracts.spent_usd(state); every task
    gets budget_usd_remaining = remaining / number_of_workers, so the workers running in
    parallel cannot overshoot the run budget together. Round = number of rounds already
    merged for this pivot (findings are tagged, never reset).
    """
    plan = current_plan(state)
    if plan is None:
        return []
    questions = plan.plan.sub_questions[:MAX_WORKERS]
    remaining = max(0.0, state.get("budget_usd", 0.0) - spent_usd(state))
    done = {f.round for f in state.get("findings", []) if f.pivot == plan.pivot}
    return [
        Send(
            "literature_worker",
            WorkerTask(
                run_id=state["run_id"],
                pivot=plan.pivot,
                round=len(done),
                sub_question=q,
                exclude_paper_ids=plan.avoid_paper_ids,
                max_tool_calls=max_tool_calls,
                budget_usd_remaining=remaining / len(questions),
            ),
        )
        for q in questions
    ]
