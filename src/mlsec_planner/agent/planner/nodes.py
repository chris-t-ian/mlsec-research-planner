"""Graph nodes (skeletons). Each node takes the state and its deps and returns a partial
state update. Errors never cross a node boundary: they become ToolError values in `errors`.
Progress is reported only through `deps.sink`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import interrupt
from pydantic import ValidationError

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
from mlsec_planner.agent.planner.llm_client import (
    guarded_node_call,
    messages_prompt_tokens,
    structured_prompt_tokens,
    worst_case_cost,
)
from mlsec_planner.agent.planner.messages import (
    judge_prompt,
    judge_retry_message,
    worker_prompt,
)
from mlsec_planner.agent.planner.prompt_files import load_prompt, render_prompt
from mlsec_planner.agent.planner.spotlight import new_boundary, untrusted_block
from mlsec_planner.agent.planner.views import assessment_for, is_running
from mlsec_planner.contracts import (
    MAX_JUDGE_RETRIES,
    MAX_PIVOTS,
    MAX_WORKERS,
    Confidence,
    Gate1Decision,
    Gate1Request,
    JudgeContext,
    LLMCall,
    NoveltyAssessment,
    NoveltyOut,
    PlannerState,
    PlanOut,
    QuoteOut,
    ResearchPlan,
    ResearchReport,
    RunStatus,
    Source,
    Verdict,
    WorkerTask,
    current_plan,
    quote_matches,
    spent_usd,
)

logger = logging.getLogger(__name__)

StateUpdate = dict[str, Any]


def planner_node(state: PlannerState, deps: PlannerDeps) -> StateUpdate:
    """Turn the idea (or the refined idea / edited plan from Gate 1) into a ResearchPlan.

    LLM output: PlanOut (topic included; template selection is not this node's job).
    pivot = state["pivots"] (Gate 1 counts pivots). avoid_paper_ids accumulates: the
    previous plan's list plus the closest_work of an assessment made for that plan.
    A "refine" with an edited_plan needs no LLM call: the edited plan is used as is.
    Returns {"plans": [plan], "llm_calls": [...]}; on budget or LLM failure no plan, but
    the LLMCalls and the status from guarded_node_call.
    """
    pivot = state.get("pivots", 0)
    previous = current_plan(state)
    decision = state.get("gate1")
    refine = decision if decision is not None and decision.action == "refine" else None
    idea = state["idea"]
    if refine is not None:
        idea = refine.refined_idea or (previous.idea if previous else idea)
    avoid = _avoid_paper_ids(state, previous)
    deps.sink.step_started("planner", "Planner", {"pivot": pivot, "idea": idea})

    if refine is not None and refine.edited_plan is not None:
        plan = ResearchPlan(idea=idea, pivot=pivot, plan=refine.edited_plan, avoid_paper_ids=avoid)
        deps.sink.step_finished("planner", plan.plan.model_dump(), {"llm": False})
        return {"plans": [plan]}

    user = _planner_user_message(idea, state, previous)
    out, update = guarded_node_call(
        state, deps.llm, "planner", PlanOut, load_prompt("planner"), user
    )
    if out is None:
        deps.sink.step_finished("planner", None, {"status": str(update.get("status"))})
        return update
    plan = ResearchPlan(idea=idea, pivot=pivot, plan=out, avoid_paper_ids=avoid)
    deps.sink.step_finished("planner", out.model_dump(), {"llm_calls": len(update["llm_calls"])})
    return {**update, "plans": [plan]}


def _avoid_paper_ids(state: PlannerState, previous: ResearchPlan | None) -> list[str]:
    ids = list(previous.avoid_paper_ids) if previous else []
    assessment = assessment_for(state, previous)
    if assessment is not None:
        ids += [cw.paper_id for cw in assessment.judgement.closest_work]
    return list(dict.fromkeys(ids))


def _planner_user_message(idea: str, state: PlannerState, previous: ResearchPlan | None) -> str:
    """prompts/planner_user.md; on a pivot with a verdict, the closest prior work and open
    gaps go in as spotlighted untrusted data (prompts/planner_prior_work.md)."""
    assessment = assessment_for(state, previous)
    if assessment is None:
        return render_prompt("planner_user", idea=idea, prior_work="")
    boundary = new_boundary()
    context = state.get("judge_context")
    titles = {p.paper_id: p.title for p in context.papers} if context else {}
    blocks = [
        untrusted_block(
            boundary,
            {"paper_id": cw.paper_id, "title": titles.get(cw.paper_id), "kind": "closest_work"},
            f"overlap: {cw.overlap}\ndifference: {cw.difference}",
        )
        for cw in assessment.judgement.closest_work
    ]
    if assessment.judgement.open_gaps:
        gaps = "\n".join(f"- {g}" for g in assessment.judgement.open_gaps)
        blocks.append(untrusted_block(boundary, {"kind": "open_gaps"}, gaps))
    prior_work = render_prompt(
        "planner_prior_work",
        verdict=assessment.judgement.verdict.value,
        blocks="\n".join(blocks),
    )
    return render_prompt("planner_user", idea=idea, prior_work=prior_work)


NO_PIVOTS_LEFT = (
    "No pivots left: refine is not available after this verdict. "
    "Choose continue (design anyway) or stop."
)
_MAX_ERROR_CHARS = 500


def gate1_node(state: PlannerState, deps: Gate1Deps) -> StateUpdate:
    """HITL Gate 1: interrupt() with a Gate1Request (current plan, the assessment for that
    plan after an ALREADY_DONE verdict, pivots left) and resume with a Gate1Decision.

    A rejected resume value (fails Gate1Decision validation, or refine after a verdict with
    no pivots left) re-interrupts with the same request plus `error`; it never routes.
    - continue: {"gate1"}; with edited_plan also a new plan (same pivot) replacing the
      current one, topic included. No pivot.
    - refine: {"gate1"}; `pivots` + 1 only after a verdict (a refine at the first Gate 1 of
      a plan is a re-plan, not a pivot).
    - stop: {"gate1", status STOPPED_BY_USER}.
    """
    plan = current_plan(state)
    if plan is None:  # routing never sends a run without a plan here
        raise RuntimeError("gate1_node needs a plan")
    assessment = assessment_for(state, plan)
    pivots = state.get("pivots", 0)
    request = Gate1Request(plan=plan, assessment=assessment, pivots_left=MAX_PIVOTS - pivots)
    deps.sink.step_started("gate1", "Gate 1", request.model_dump(mode="json"))

    while True:
        decision, error = _parse_gate1(interrupt(request), request)
        if decision is not None:
            break
        logger.info("gate1: resume value rejected: %s", error)
        request = Gate1Request(
            plan=plan,
            assessment=assessment,
            pivots_left=request.pivots_left,
            error=error,
        )

    update: StateUpdate = {"gate1": decision}
    if decision.action == "continue" and decision.edited_plan is not None:
        update["plans"] = [plan.model_copy(update={"plan": decision.edited_plan})]
    elif decision.action == "refine" and assessment is not None:
        update["pivots"] = pivots + 1
    elif decision.action == "stop":
        update["status"] = RunStatus.STOPPED_BY_USER
    deps.sink.step_finished("gate1", decision.model_dump(mode="json"))
    return update


def _parse_gate1(raw: Any, request: Gate1Request) -> tuple[Gate1Decision | None, str | None]:
    """(decision, None) if `raw` is acceptable for `request`, else (None, error message)."""
    if isinstance(raw, Gate1Decision):
        decision = raw
    else:
        try:
            decision = Gate1Decision.model_validate(raw)
        except ValidationError as exc:
            return None, _validation_message(exc)
    if decision.action == "refine" and request.assessment is not None and request.pivots_left == 0:
        return None, NO_PIVOTS_LEFT
    return decision, None


def _validation_message(exc: ValidationError) -> str:
    """Field paths and messages only: never the submitted values."""
    parts = []
    for err in exc.errors()[:3]:
        loc = ".".join(str(x) for x in err["loc"]) or "decision"
        parts.append(f"{loc}: {err['msg']}")
    msg = "Invalid Gate 1 decision: " + "; ".join(parts)
    return msg[: _MAX_ERROR_CHARS - 1] + "…" if len(msg) > _MAX_ERROR_CHARS else msg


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
    """Novelty judge (decision 3).

    NoveltyOut via the guarded client, then validated against
    judge_context.validation_ctx() (references) and every quote checked with
    contracts.quote_matches against its passage. Any problem -> at most ONE judge-level
    retry in total, naming the problems. After it:
    - references still invalid -> no assessment, status FAILED (partial report);
    - quotes still failing -> recorded in failed_quotes (label: UNVERIFIED if none left).
    If the retry itself is refused (budget) or fails after a first answer with valid
    references, that first answer is kept with its failed quotes and the guard's status.
    N for "no prior work found" = unique papers in JudgeContext; n_papers_retrieved from
    MergedLiterature. Returns {"assessment", "llm_calls"} (+ "status" on a stop).
    """
    plan = current_plan(state)
    context = state.get("judge_context")
    if plan is None or context is None:  # routing never sends a run without them here
        raise RuntimeError("judge_node needs a plan and a judge context")
    deps.sink.step_started(
        "judge",
        "Novelty judge",
        {"papers": len(context.papers), "passages": len(context.passages)},
    )
    system, user = judge_prompt(plan, context)
    out, update = guarded_node_call(state, deps.llm, "judge", NoveltyOut, system, user)
    calls: list[LLMCall] = list(update["llm_calls"])
    if out is None:
        return _judge_stop(deps, calls, update["status"])
    check = _check_judgement(out, context)
    retries = 0
    status: RunStatus | None = None
    if check.problems:
        retry_state = {**state, "llm_calls": [*state.get("llm_calls", []), *calls]}
        retry_user = judge_retry_message(user, check.problems)
        out2, update2 = guarded_node_call(
            retry_state,  # type: ignore[arg-type]
            deps.llm,
            "judge",
            NoveltyOut,
            system,
            retry_user,
        )
        calls += update2["llm_calls"]
        if out2 is not None:
            retries = 1
            check = _check_judgement(out2, context)
        else:
            status = update2["status"]
    if check.judgement is None:
        return _judge_stop(deps, calls, status or RunStatus.FAILED)

    literature = state.get("literature")
    judged = list(dict.fromkeys(p.paper_id for p in context.papers))
    sources_failed = literature.sources_failed if literature else []
    assessment = NoveltyAssessment(
        pivot=plan.pivot,
        judgement=check.judgement,
        confidence=_effective_confidence(check.judgement, sources_failed),
        judge_retries=retries,
        failed_quotes=check.failed_quotes,
        judged_paper_ids=judged,
        n_papers_retrieved=len(literature.papers) if literature else len(judged),
        sources_ok=literature.sources_ok if literature else [],
        sources_failed=sources_failed,
    )
    deps.sink.step_finished(
        "judge",
        assessment.label,
        {"retries": retries, "failed_quotes": len(check.failed_quotes)},
    )
    result: StateUpdate = {"assessment": assessment, "llm_calls": calls}
    if status is not None:
        result["status"] = status
    return result


@dataclass(frozen=True)
class _JudgementCheck:
    judgement: NoveltyOut | None  # None: references outside the judge context
    failed_quotes: list[QuoteOut]
    problems: list[str]  # named in the retry message


def _check_judgement(out: NoveltyOut, context: JudgeContext) -> _JudgementCheck:
    try:
        judgement = NoveltyOut.model_validate(
            out.model_dump(), context=context.validation_ctx().as_dict()
        )
    except ValidationError as exc:
        problems = [
            f"{'.'.join(str(x) for x in e['loc']) or 'answer'}: {e['msg']}" for e in exc.errors()
        ]
        return _JudgementCheck(None, [], problems)
    texts = {p.passage_id: p.text for p in context.passages}
    failed = [
        q
        for cw in judgement.closest_work
        for q in cw.quotes
        if not quote_matches(q.quote, texts[q.passage_id])
    ]
    problems = [f'passage {q.passage_id}: quote not found verbatim: "{q.quote}"' for q in failed]
    return _JudgementCheck(judgement, failed, problems)


def _effective_confidence(judgement: NoveltyOut, sources_failed: list[Source]) -> Confidence:
    """Decision 1, as NoveltyAssessment validates it: a 'not found' with a failed source is
    at most medium. The contract only rejects; this applies the same rule. No other caps."""
    if (
        judgement.verdict == Verdict.NO_PRIOR_WORK_FOUND
        and sources_failed
        and judgement.confidence == "high"
    ):
        return "medium"
    return judgement.confidence


def _judge_stop(deps: JudgeDeps, calls: list[LLMCall], status: RunStatus) -> StateUpdate:
    deps.sink.step_finished("judge", None, {"status": str(status)})
    return {"llm_calls": calls, "status": status}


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


_STATUS_WARNINGS = {
    RunStatus.BUDGET_EXHAUSTED: "Run budget exhausted: this is a partial report.",
    RunStatus.FAILED: "An LLM call failed after retries: this is a partial report.",
}


def writer_node(state: PlannerState, deps: WriterDeps) -> StateUpdate:
    """Deterministic writer, no LLM and no WriterOut model.

    Assembles the ResearchReport from state (plans, assessment, design, critic, cost and
    call count from llm_calls, warnings). A run that reaches the writer still RUNNING is
    COMPLETED; any other status is kept. The verdict text is NoveltyAssessment.label, never
    reworded. Markdown rendering is not implemented yet (next session).

    Returns {"report": ResearchReport, "status": final status}.
    """
    deps.sink.step_started("writer", "Writer", None)
    status = RunStatus.COMPLETED if is_running(state) else state["status"]
    warnings = [w for s, w in _STATUS_WARNINGS.items() if s == status]
    report = ResearchReport(
        run_id=state["run_id"],
        status=status,
        idea=state["idea"],
        plans=state.get("plans", []),
        assessment=state.get("assessment"),
        design=state.get("design"),
        critic=state.get("critic"),
        cost_usd=spent_usd(state),
        n_llm_calls=len(state.get("llm_calls", [])),
        warnings=warnings,
    )
    deps.sink.step_finished("writer", report.model_dump(mode="json"), {"status": str(status)})
    return {"report": report, "status": status}


GuardedPhase = Literal["literature", "judge"]


def budget_guard(state: PlannerState, deps: BudgetGuardDeps, *, phase: GuardedPhase) -> StateUpdate:
    """Graceful routing checkpoint before a phase (literature, judge). It is NOT the hard
    stop: that is llm_client.guarded_call / guarded_messages_call, which refuses any single
    LLM attempt that could overshoot.

    remaining = state["budget_usd"] - contracts.spent_usd(state). When the phase's estimate
    (phase_estimate_usd) does not fit, the phase is not started: status BUDGET_EXHAUSTED,
    and the graph routes to the writer for a partial report.

    Returns {} while the phase fits.
    """
    remaining = state.get("budget_usd", 0.0) - spent_usd(state)
    estimate = phase_estimate_usd(state, deps, phase)
    step = f"budget_guard:{phase}"
    deps.sink.step_started(step, "Budget check", {"phase": phase})
    fits = estimate <= remaining
    deps.sink.step_finished(
        step, {"fits": fits}, {"estimate_usd": estimate, "remaining_usd": remaining}
    )
    if fits:
        return {}
    logger.info("budget_guard: %s skipped (needs $%.4f, $%.4f left)", phase, estimate, remaining)
    return {"status": RunStatus.BUDGET_EXHAUSTED}


def phase_estimate_usd(state: PlannerState, deps: BudgetGuardDeps, phase: GuardedPhase) -> float:
    """Worst-case cost of a phase, per decision 4.

    literature: for each of the first MAX_WORKERS sub-questions, worker_max_tool_calls steps
    at the worst-case cost of that worker's first step (prompt incl. tool schemas, plus the
    full output cap). Later steps carry tool results too; the output cap dominates at
    current prices and each worker's hard stop covers the rest (decision log D6).
    judge: one attempt plus one retry, each at the worst-case cost of the real judge
    prompt (judge context already built).
    """
    plan = current_plan(state)
    if plan is None:
        return 0.0
    if phase == "literature":
        w = deps.worker_llm
        total = 0.0
        for q in plan.plan.sub_questions[:MAX_WORKERS]:
            system, user = worker_prompt(q)
            messages = [SystemMessage(content=system), HumanMessage(content=user)]
            step = worst_case_cost(messages_prompt_tokens(w, messages), w.max_tokens, w.price)
            total += deps.settings.planner.worker_max_tool_calls * step
        return total
    context = state.get("judge_context")
    if context is None:
        return 0.0
    j = deps.judge_llm
    system, user = judge_prompt(plan, context)
    tokens = structured_prompt_tokens(j, NoveltyOut, system, user)
    return (1 + MAX_JUDGE_RETRIES) * worst_case_cost(tokens, j.max_tokens, j.price)
