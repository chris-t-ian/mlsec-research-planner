"""Graph nodes (skeletons). Each node takes the state and its deps and returns a partial
state update. Errors never cross a node boundary: they become ToolError values in `errors`.
Progress is reported only through `deps.sink`.
"""

from __future__ import annotations

from typing import Any

from mlsec_planner.agent.planner.deps import (
    BudgetGuardDeps,
    CriticDeps,
    DesignerDeps,
    Gate1Deps,
    Gate2Deps,
    JudgeContextDeps,
    JudgeDeps,
    LiteratureWorkerDeps,
    MergeDeps,
    PlannerDeps,
    WriterDeps,
)
from mlsec_planner.contracts import PlannerState, WorkerTask

StateUpdate = dict[str, Any]


def planner_node(state: PlannerState, deps: PlannerDeps) -> StateUpdate:
    """Turn the idea (or the refined idea / edited plan from Gate 1) into a ResearchPlan.

    LLM output: PlanOut. Builds a ResearchPlan with pivot = state["pivots"] and
    avoid_paper_ids = closest_work of the previous assessment on a pivot.
    Returns {"plans": [plan], "llm_calls": [...]}.
    """
    raise NotImplementedError


def gate1_node(state: PlannerState, deps: Gate1Deps) -> StateUpdate:
    """HITL Gate 1: interrupt() with a Gate1Request (current plan, the assessment after an
    ALREADY_DONE verdict, pivots left) and resume with a Gate1Decision.

    Returns {"gate1": decision}; on "refine" also increments `pivots` (max MAX_PIVOTS);
    on "stop" sets status STOPPED_BY_USER.
    """
    raise NotImplementedError


def literature_worker_node(task: WorkerTask, deps: LiteratureWorkerDeps) -> StateUpdate:
    """One literature worker for one sub-question and round (payload of Send).

    Tool-calling loop over deps.sources with at most task.max_tool_calls calls. Arguments are
    validated as SearchRequest and never taken from retrieved text. Source text reaches the
    LLM only spotlighted. Every step goes through llm_client.guarded_messages_call against
    task.budget_usd_remaining; on BudgetExceeded the worker stops searching and returns what
    it has (plus the LLMCalls carried by the exception). Returns {"findings":
    [LiteratureFindings], "llm_calls": [...], "errors": [...]}.
    """
    raise NotImplementedError


def merge_node(state: PlannerState, deps: MergeDeps) -> StateUpdate:
    """Merge the findings of the current pivot (all rounds) with tools.sources.dedupe.

    Returns {"literature": MergedLiterature, "lit_round": round + 1}; `saturated` uses the
    threshold from settings.
    """
    raise NotImplementedError


def build_judge_context(state: PlannerState, deps: JudgeContextDeps) -> StateUpdate:
    """Cut MergedLiterature down to what fits the judge prompt (per-paper caps, context
    budget). Decision 1: only these papers count as judged.

    Returns {"judge_context": JudgeContext}.
    """
    raise NotImplementedError


def judge_node(state: PlannerState, deps: JudgeDeps) -> StateUpdate:
    """Novelty judge. Validates NoveltyOut with judge_context.validation_ctx(), checks every
    quote with contracts.quote_matches, retries once (MAX_JUDGE_RETRIES) naming failing
    quotes, then records the rest in failed_quotes. Applies the confidence caps.

    Returns {"assessment": NoveltyAssessment, "llm_calls": [...]}.
    """
    raise NotImplementedError


def designer_node(state: PlannerState, deps: DesignerDeps) -> StateUpdate:
    """Experiment designer. Template comes from contracts.template_for(plan topic), never
    from the LLM. LLM output: DesignOut, then (if a template exists) a config validated
    against TEMPLATES[template].llm_json_schema(). The estimate comes from
    experiments.compute_estimate. On revision, uses the critic report and Gate 2 feedback.

    Returns {"design": ExperimentDesign, "llm_calls": [...]}.
    """
    raise NotImplementedError


def critic_node(state: PlannerState, deps: CriticDeps) -> StateUpdate:
    """Run every deterministic check in critic_checks plus the LLM overclaiming check
    (OverclaimOut). Returns {"critic": CriticReport, "llm_calls": [...]}.
    """
    raise NotImplementedError


def gate2_node(state: PlannerState, deps: Gate2Deps) -> StateUpdate:
    """HITL Gate 2: interrupt() with a Gate2Request and resume with a Gate2Decision.

    Returns {"gate2": decision}; on "revise" increments `revisions` (max MAX_REVISIONS);
    on "stop" sets status STOPPED_BY_USER.
    """
    raise NotImplementedError


def writer_node(state: PlannerState, deps: WriterDeps) -> StateUpdate:
    """Deterministic writer, no LLM and no WriterOut model.

    Assembles the ResearchReport from state (plans, assessment, design, critic, cost and
    call count from llm_calls, warnings) and renders it to Markdown with a fixed template.
    The verdict text is NoveltyAssessment.label, never reworded. The Markdown is not stored
    in PlannerState: it is a pure function of `report` and can be re-rendered at any time.

    Returns {"report": ResearchReport, "status": final status}.
    """
    raise NotImplementedError


def budget_guard(state: PlannerState, deps: BudgetGuardDeps) -> StateUpdate:
    """Graceful routing checkpoint, run before each phase (planning, a literature round, the
    judge, design, critic). It is NOT the hard stop: that is llm_client.guarded_call /
    guarded_messages_call, which refuses any single LLM attempt that could overshoot.

    remaining = state["budget_usd"] - contracts.spent_usd(state). When the next phase's
    estimated worst-case cost (llm_client.worst_case_cost over the calls that phase can
    make) does not fit `remaining`, the phase is not started: sets status
    BUDGET_EXHAUSTED so the graph routes to the writer for a partial report with what the
    earlier phases produced.

    Returns {} while the next phase fits.
    """
    raise NotImplementedError
