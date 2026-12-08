"""Conditional-edge functions (skeletons). Each returns the name of the next node.

The fan-out to workers is not a routing decision on its own: when a router returns
"literature_worker", build_graph expands it with `worker_sends`.
"""

from __future__ import annotations

from typing import Literal

from langgraph.types import Send

from mlsec_planner.contracts import PlannerState


def after_gate1(
    state: PlannerState,
) -> Literal["planner", "literature_worker", "designer", "writer"]:
    """continue on the first pass -> literature_worker; continue after ALREADY_DONE ->
    designer (replication); refine -> planner (pivot); stop -> writer.
    """
    raise NotImplementedError


def after_merge(state: PlannerState) -> Literal["literature_worker", "build_judge_context"]:
    """Another literature round while not saturated and rounds remain; else the judge."""
    raise NotImplementedError


def after_judge(state: PlannerState) -> Literal["gate1", "designer"]:
    """ALREADY_DONE -> gate1; PARTIALLY_DONE and NO_PRIOR_WORK_FOUND -> designer."""
    raise NotImplementedError


def after_critic(state: PlannerState) -> Literal["designer", "gate2"]:
    """A design-targeted blocker with revisions left -> designer; else gate2. Assessment
    blockers never route (shown at Gate 2).
    """
    raise NotImplementedError


def after_gate2(state: PlannerState) -> Literal["designer", "writer"]:
    """revise -> designer; approve and stop -> writer."""
    raise NotImplementedError


def worker_sends(state: PlannerState) -> list[Send]:
    """One Send("literature_worker", WorkerTask) per sub-question of the current plan
    (max MAX_WORKERS), excluding the plan's avoid_paper_ids.

    Budget split: remaining = state["budget_usd"] - contracts.spent_usd(state); every task
    gets budget_usd_remaining = remaining / number_of_workers, so the workers running in
    parallel cannot overshoot the run budget together.
    """
    raise NotImplementedError
