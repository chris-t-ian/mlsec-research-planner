"""Read-only views on PlannerState shared by nodes and routing."""

from __future__ import annotations

from mlsec_planner.contracts import (
    NoveltyAssessment,
    PlannerState,
    ResearchPlan,
    RunStatus,
    current_plan,
)


def is_running(state: PlannerState) -> bool:
    """False once a node set a final status (budget exhausted, failed, stopped)."""
    return state.get("status", RunStatus.RUNNING) == RunStatus.RUNNING


def assessment_for(state: PlannerState, plan: ResearchPlan | None) -> NoveltyAssessment | None:
    """The assessment made for `plan`'s pivot, if any. An older pivot's assessment does not
    count: after a pivot, the first Gate 1 of the new plan has no verdict yet."""
    assessment = state.get("assessment")
    if plan is None or assessment is None or assessment.pivot != plan.pivot:
        return None
    return assessment


def current_assessment(state: PlannerState) -> NoveltyAssessment | None:
    """The assessment made for the current plan, if any."""
    return assessment_for(state, current_plan(state))
