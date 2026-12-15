"""Conditional-edge functions (skeletons). Each returns the name of the next node.

The fan-out to workers is not a routing decision on its own: when a router returns
"literature_worker", build_graph expands it with `worker_sends`.
"""

from __future__ import annotations

from typing import Literal

from langgraph.types import Send

from mlsec_planner.agent.planner.views import current_assessment, is_running
from mlsec_planner.contracts import (
    MAX_REVISIONS,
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
    """continue on the first pass -> literature_worker; continue after an assessment
    (ALREADY_DONE, "design anyway") -> writer here; build_graph sends it to the designer
    when planner.design_enabled (_after_gate1_design); refine -> planner; stop -> writer.
    """
    decision = state.get("gate1")
    if decision is None or decision.action == "stop" or not is_running(state):
        return "writer"
    if decision.action == "refine":
        return "planner"
    if current_assessment(state) is not None:
        return "writer"  # "design anyway": the builder routes it to the designer if enabled
    return "literature_worker"


def after_budget_guard(state: PlannerState) -> Literal["continue", "writer"]:
    """The phase fits -> continue with it; budget exhausted -> writer (partial report)."""
    return "continue" if is_running(state) else "writer"


def literature_stop_reason(
    state: PlannerState, *, max_rounds: int, budget_fits: bool
) -> Literal["continue", "saturated", "max_rounds", "budget", "stopped"]:
    """Why the literature phase ends after a merge, or "continue" (decision A2.2).

    Another round needs ALL of: the last round added at least planner.saturation_min_new_papers
    new unique papers (MergedLiterature.saturated is False; the merge counted them after
    dedupe on canonical ids), fewer than `max_rounds` (planner.max_lit_rounds) rounds so far,
    and a budget that allows the round (`budget_fits`, from the budget guard's estimate).
    """
    literature = state.get("literature")
    if literature is None or not is_running(state):
        return "stopped"
    if literature.saturated:
        return "saturated"
    if literature.rounds >= max_rounds:
        return "max_rounds"
    return "continue" if budget_fits else "budget"


def after_merge(
    state: PlannerState, *, max_rounds: int, budget_fits: bool = True
) -> Literal["literature_worker", "build_judge_context"]:
    """Another literature round (see `literature_stop_reason`), else the judge context.
    build_graph expands "literature_worker" with `worker_sends`, which passes the papers
    found so far as exclude_paper_ids so the workers look for what is missing."""
    reason = literature_stop_reason(state, max_rounds=max_rounds, budget_fits=budget_fits)
    return "literature_worker" if reason == "continue" else "build_judge_context"


def after_judge(state: PlannerState) -> Literal["gate1", "designer", "writer"]:
    """ALREADY_DONE -> gate1 (also with no pivots left: "continue" must stay reachable);
    PARTIALLY_DONE and NO_PRIOR_WORK_FOUND -> writer here (build_graph sends them to the
    designer when planner.design_enabled).
    No assessment, or a final status (budget, failure) -> writer.
    """
    assessment = current_assessment(state)
    if not is_running(state) or assessment is None:
        return "writer"
    if assessment.judgement.verdict == Verdict.ALREADY_DONE:
        return "gate1"
    return "writer"  # the builder routes it to the designer if design is enabled


def after_critic(state: PlannerState) -> Literal["designer", "gate2"]:
    """A design-targeted blocker with revisions left -> designer; else gate2. Assessment
    blockers never route (shown at Gate 2).

    The critic node has already incremented `revisions` when it routes back, so "left" is
    counted at the revision the report was made at (critic.revision), the same number the
    node tested; the loop ends at MAX_REVISIONS."""
    critic = state.get("critic")
    if critic is not None and critic.needs_redesign and critic.revision < MAX_REVISIONS:
        return "designer"
    return "gate2"


def after_gate2(state: PlannerState) -> Literal["designer", "writer"]:
    """revise -> designer; approve and stop -> writer. No decision or a final status
    (stopped, budget) -> writer."""
    decision = state.get("gate2")
    if decision is None or not is_running(state):
        return "writer"
    return "designer" if decision.action == "revise" else "writer"


def worker_sends(state: PlannerState, *, max_tool_calls: int) -> list[Send]:
    """One Send("literature_worker", WorkerTask) per sub-question of the current plan
    (at most MAX_WORKERS, enforced here whatever the plan holds), excluding the plan's
    avoid_paper_ids. `max_tool_calls` = planner.worker_max_tool_calls (bound by build_graph).

    Budget split: remaining = state["budget_usd"] - contracts.spent_usd(state); every task
    gets budget_usd_remaining = remaining / number_of_workers, so the workers running in
    parallel cannot overshoot the run budget together. Round = number of rounds already
    merged for this pivot (findings are tagged, never reset). exclude_paper_ids = the plan's
    avoid_paper_ids plus every id (canonical and alternative) merged for this pivot so far.
    """
    plan = current_plan(state)
    if plan is None:
        return []
    questions = plan.plan.sub_questions[:MAX_WORKERS]
    remaining = max(0.0, state.get("budget_usd", 0.0) - spent_usd(state))
    done = {f.round for f in state.get("findings", []) if f.pivot == plan.pivot}
    # Later rounds: what this pivot has found so far is excluded, so the workers search for
    # what is missing (the first round has no merged literature for this pivot yet).
    literature = state.get("literature")
    known = (
        [i for p in literature.papers for i in (p.paper_id, *p.alt_ids)]
        if done and literature is not None and literature.pivot == plan.pivot
        else []
    )
    exclude = list(dict.fromkeys([*plan.avoid_paper_ids, *known]))
    return [
        Send(
            "literature_worker",
            WorkerTask(
                run_id=state["run_id"],
                pivot=plan.pivot,
                round=len(done),
                sub_question=q,
                exclude_paper_ids=exclude,
                max_tool_calls=max_tool_calls,
                budget_usd_remaining=remaining / len(questions),
            ),
        )
        for q in questions
    ]
