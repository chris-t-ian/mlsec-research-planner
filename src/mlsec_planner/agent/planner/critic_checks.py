"""Deterministic critic checks (skeletons), one per CheckName except OVERCLAIMING (LLM).

Checks and thresholds are owned by Chris; these are signatures only.
"""

from __future__ import annotations

from collections.abc import Callable

from mlsec_planner.contracts import (
    CheckName,
    CriticFinding,
    ExperimentDesign,
    JudgeContext,
    NoveltyAssessment,
    quote_matches,
)

# The quote check compares quotes with this function and nothing else: the judge node and
# the critic share one definition of "verbatim" (contracts.quote_matches).
QUOTE_MATCHER: Callable[[str, str], bool] = quote_matches


def check_quote_match(assessment: NoveltyAssessment, context: JudgeContext) -> list[CriticFinding]:
    """Re-check every quote of assessment.judgement against its passage text in `context`
    with QUOTE_MATCHER. Mismatches are blockers with target="assessment" (never route;
    shown at Gate 2), ref = passage_id.
    """
    raise NotImplementedError


def check_baseline(design: ExperimentDesign) -> list[CriticFinding]:
    """The config names at least one baseline appropriate to its template."""
    raise NotImplementedError


def check_seeds(design: ExperimentDesign) -> list[CriticFinding]:
    """Enough distinct seeds for the claims made (schema minimum is MIN_SEEDS)."""
    raise NotImplementedError


def check_sample_size(design: ExperimentDesign) -> list[CriticFinding]:
    """Sample sizes support the chosen metrics (e.g. MIN_EVENTS_AT_FPR for TPR@FPR)."""
    raise NotImplementedError


def check_budget(design: ExperimentDesign, budget_usd_remaining: float) -> list[CriticFinding]:
    """The compute estimate fits the remaining budget and the local hardware."""
    raise NotImplementedError


def check_template_runnable(design: ExperimentDesign) -> list[CriticFinding]:
    """The config's template is RUNNABLE; otherwise the design cannot be executed."""
    raise NotImplementedError


DETERMINISTIC_CHECKS: dict[CheckName, Callable[..., list[CriticFinding]]] = {
    CheckName.QUOTE_MATCH: check_quote_match,
    CheckName.BASELINE: check_baseline,
    CheckName.SEEDS: check_seeds,
    CheckName.SAMPLE_SIZE: check_sample_size,
    CheckName.BUDGET: check_budget,
    CheckName.TEMPLATE_RUNNABLE: check_template_runnable,
}
