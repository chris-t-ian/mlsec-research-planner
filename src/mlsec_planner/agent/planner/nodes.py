"""Graph nodes (skeletons). Each node takes the state and its deps and returns a partial
state update. Errors never cross a node boundary: they become ToolError values in `errors`.
Progress is reported only through `deps.sink`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
)
from langgraph.types import interrupt
from pydantic import ValidationError

from mlsec_planner.agent.planner import critic_checks, external_rank, overclaim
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
from mlsec_planner.agent.planner.designer_config import config_out_model, finalize_config
from mlsec_planner.agent.planner.idea_guard import IdeaRejected, prepare_idea
from mlsec_planner.agent.planner.llm_client import (
    BudgetExceeded,
    GuardedLLMCallError,
    GuardedReplayMissError,
    failure_meta,
    fits_budget,
    guarded_messages_call,
    guarded_node_call,
    messages_prompt_tokens,
    structured_prompt_tokens,
    worst_case_cost,
)
from mlsec_planner.agent.planner.messages import (
    designer_prompt,
    judge_prompt,
    judge_retry_message,
    worker_prompt,
)
from mlsec_planner.agent.planner.prompt_files import PromptFiles
from mlsec_planner.agent.planner.quote_check import REASON_NOT_VERBATIM, quote_failure_reason
from mlsec_planner.agent.planner.spotlight import new_boundary, untrusted_block
from mlsec_planner.agent.planner.target_terms import filter_target_terms
from mlsec_planner.agent.planner.views import assessment_for, is_running
from mlsec_planner.agent.planner.worker_tools import (
    parse_request,
    render_response,
    status_line,
    tool_name,
)
from mlsec_planner.contracts import (
    MAX_JUDGE_RETRIES,
    MAX_PIVOTS,
    MAX_REVISIONS,
    MAX_WORKERS,
    Confidence,
    CriticFinding,
    CriticReport,
    DesignOut,
    ExperimentConfig,
    ExperimentDesign,
    Gate1Decision,
    Gate1Request,
    Gate2Decision,
    Gate2Request,
    JudgeContext,
    LiteratureFindings,
    LLMCall,
    MergedLiterature,
    NoveltyAssessment,
    NoveltyOut,
    PaperRef,
    Passage,
    PlannerState,
    PlanOut,
    QuoteOut,
    ResearchPlan,
    ResearchReport,
    RunStatus,
    SearchResponse,
    Source,
    ToolError,
    Verdict,
    WorkerTask,
    current_plan,
    spent_usd,
    template_for,
)
from mlsec_planner.events import FAILURE_KEY, FAILURE_LLM_ERROR, FAILURE_REPLAY_MISS
from mlsec_planner.experiments.estimate import EstimateCoefficients, compute_estimate
from mlsec_planner.tools.sources.base import SourceClient
from mlsec_planner.tools.sources.dedupe import dedupe
from mlsec_planner.tools.sources.ids import normalize_paper_id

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
    try:
        # normalized once; returned as state["idea"] so the critic (O3) and the writer
        # (report.idea) never see the raw text (defence in depth, see idea_guard)
        base_idea = prepare_idea(state["idea"], deps.settings)
        idea = base_idea
        if refine is not None:
            idea = prepare_idea(
                refine.refined_idea or (previous.idea if previous else base_idea), deps.settings
            )
    except IdeaRejected as exc:
        logger.warning("planner: idea rejected (%s)", exc.reason)
        deps.sink.step_started("planner", "Planner", {"pivot": pivot})
        deps.sink.step_finished(
            "planner", None, {"status": str(RunStatus.FAILED), "reason": exc.reason}
        )
        return {"status": RunStatus.FAILED}
    avoid = _avoid_paper_ids(state, previous)
    deps.sink.step_started("planner", "Planner", {"pivot": pivot, "idea": idea})

    if refine is not None and refine.edited_plan is not None:
        edited = _grounded_terms(refine.edited_plan, idea, deps)
        plan = ResearchPlan(idea=idea, pivot=pivot, plan=edited, avoid_paper_ids=avoid)
        deps.sink.step_finished("planner", plan.plan.model_dump(), {"llm": False})
        return {"plans": [plan], "idea": base_idea}

    user = _planner_user_message(deps.prompts, idea, state, previous)
    out, update = guarded_node_call(
        state, deps.llm, "planner", PlanOut, deps.prompts.load("planner"), user
    )
    if out is None:
        deps.sink.step_finished(
            "planner", None, {"status": str(update.get("status")), **failure_meta(update)}
        )
        return update
    out = _grounded_terms(out, idea, deps)
    plan = ResearchPlan(idea=idea, pivot=pivot, plan=out, avoid_paper_ids=avoid)
    deps.sink.step_finished("planner", out.model_dump(), {"llm_calls": len(update["llm_calls"])})
    return {**update, "plans": [plan], "idea": base_idea}


def _grounded_terms(out: PlanOut, idea: str, deps: PlannerDeps) -> PlanOut:
    """Keep only target_terms that occur in the idea text the plan was made from (search
    arguments never come from retrieved text). Dropped terms: a warning and one event."""
    if not out.target_terms:
        return out
    kept, dropped = filter_target_terms(out.target_terms, idea)
    if dropped:
        logger.warning("planner: dropped %d target term(s) not found in the idea", len(dropped))
        deps.sink.step_started("planner_target_terms", "Target terms", {"dropped": dropped})
        deps.sink.step_finished(
            "planner_target_terms",
            {"kept": kept, "dropped": dropped},
            {"reason": "term does not occur in the idea text"},
        )
    return out.model_copy(update={"target_terms": kept})


def _avoid_paper_ids(state: PlannerState, previous: ResearchPlan | None) -> list[str]:
    ids = list(previous.avoid_paper_ids) if previous else []
    assessment = assessment_for(state, previous)
    if assessment is not None:
        ids += [cw.paper_id for cw in assessment.judgement.closest_work]
    return list(dict.fromkeys(ids))


def _planner_user_message(
    prompts: PromptFiles, idea: str, state: PlannerState, previous: ResearchPlan | None
) -> str:
    """prompts/planner_user.md; on a pivot with a verdict, the closest prior work and open
    gaps go in as spotlighted untrusted data (prompts/planner_prior_work.md)."""
    assessment = assessment_for(state, previous)
    if assessment is None:
        return prompts.render("planner_user", idea=idea, prior_work="")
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
    prior_work = prompts.render(
        "planner_prior_work",
        verdict=assessment.judgement.verdict.value,
        blocks="\n".join(blocks),
    )
    return prompts.render("planner_user", idea=idea, prior_work=prior_work)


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


def _validation_message(exc: ValidationError, gate: str = "Gate 1") -> str:
    """Known contract field names and messages only: never submitted values or unknown keys
    (a key can carry a secret), which are reported as "unknown field"."""
    known = set(Gate2Decision.model_fields if gate == "Gate 2" else Gate1Decision.model_fields)
    parts = []
    for err in exc.errors()[:3]:
        head = err["loc"][0] if err["loc"] else None  # only the top-level field is named
        loc = "decision" if head is None else head if head in known else "unknown field"
        parts.append(f"{loc}: {err['msg']}")
    msg = f"Invalid {gate} decision: " + "; ".join(parts)
    return msg[: _MAX_ERROR_CHARS - 1] + "…" if len(msg) > _MAX_ERROR_CHARS else msg


def literature_worker_node(task: WorkerTask, deps: LiteratureWorkerDeps) -> StateUpdate:
    """One literature worker for one sub-question and round (payload of Send).

    Tool-calling loop over deps.sources with at most task.max_tool_calls tool calls; the
    worker stops without a further LLM call once the limit is reached. Arguments are
    validated as SearchRequest (worker_tools.parse_request), never taken from retrieved
    text. Source text reaches the LLM only spotlighted. Every step goes through
    llm_client.guarded_messages_call against task.budget_usd_remaining; on BudgetExceeded
    or an LLM failure the worker stops and returns what it has (plus the LLMCalls).
    Never writes `status`: workers run in parallel, the judge's budget guard decides.
    Returns {"findings": [LiteratureFindings], "llm_calls": [...], "errors": [...]}.
    """
    q = task.sub_question
    step_id = f"literature_worker:{q.id}"
    deps.sink.step_started(step_id, "Literature worker", {"sub_question": q.question})
    sources = {tool_name(s): s for s in deps.sources}
    exclude = {normalize_paper_id(i) for i in task.exclude_paper_ids}
    cap = deps.settings.planner.lit_top_k
    system, user = worker_prompt(deps.prompts, q, pivot=task.pivot, round=task.round)
    messages: list[BaseMessage] = [SystemMessage(content=system), HumanMessage(content=user)]
    calls: list[LLMCall] = []
    papers: list[PaperRef] = []
    passages: list[Passage] = []
    queries: list[tuple[Source, str]] = []
    sources_ok: list[Source] = []
    errors: list[ToolError] = []
    n_tool_calls = 0
    spent = 0.0
    failure: str | None = None

    while n_tool_calls < task.max_tool_calls:
        try:
            ai, step_calls = guarded_messages_call(
                task, spent, deps.llm, "literature_worker", messages
            )
        except (BudgetExceeded, GuardedLLMCallError) as exc:
            logger.info("%s: stopped early (%s)", step_id, type(exc).__name__)
            if isinstance(exc, GuardedLLMCallError):
                failure = (
                    FAILURE_REPLAY_MISS
                    if isinstance(exc, GuardedReplayMissError)
                    else FAILURE_LLM_ERROR
                )
            calls += exc.llm_calls
            break
        calls += step_calls
        spent += sum(c.usd for c in step_calls)
        messages.append(ai)
        if not ai.tool_calls:
            break
        for tc in ai.tool_calls[: task.max_tool_calls - n_tool_calls]:
            n_tool_calls += 1
            content = _run_tool(
                tc, sources, cap, exclude, deps, queries, sources_ok, errors, papers, passages
            )
            messages.append(ToolMessage(content=content, tool_call_id=tc.get("id") or ""))

    findings = LiteratureFindings(
        pivot=task.pivot,
        round=task.round,
        sub_question_id=q.id,
        papers=papers,
        passages=passages,
        queries_run=queries,
        sources_ok=sources_ok,
        errors=errors,
    )
    deps.sink.step_finished(
        step_id,
        {"papers": len(papers), "passages": len(passages)},
        {
            "tool_calls": n_tool_calls,
            "llm_calls": len(calls),
            "errors": len(errors),
            **({FAILURE_KEY: failure} if failure else {}),
        },
    )
    return {"findings": [findings], "llm_calls": calls, "errors": errors}


def _run_tool(
    tc: ToolCall,
    sources: dict[str, SourceClient],
    cap: int,
    exclude: set[str],
    deps: LiteratureWorkerDeps,
    queries: list[tuple[Source, str]],
    sources_ok: list[Source],
    errors: list[ToolError],
    papers: list[PaperRef],
    passages: list[Passage],
) -> str:
    """Execute one tool call; collect its results; return the tool message for the LLM."""
    source = sources.get(tc["name"])
    if source is None:
        return status_line(status="unknown_tool", tools=sorted(sources))
    req = parse_request(tc["args"], max_results_cap=cap)
    if isinstance(req, list):
        return status_line(status="invalid_arguments", problems=req)
    try:
        resp = source.search(req)
    except Exception as exc:  # the protocol says never raise; the node boundary must hold
        logger.exception("%s.search raised", source.name.value)
        resp = SearchResponse(
            source=source.name,
            request=req,
            error=ToolError(
                source=source.name,
                kind="http",
                retryable=False,
                message=f"search raised {type(exc).__name__}",
                query=req.query,
            ),
        )
    queries.append((source.name, req.query))
    deps.sink.tool_result(
        tc["name"],
        req.model_dump(mode="json"),
        {"papers": len(resp.papers), "passages": len(resp.passages), "error": resp.error},
    )
    if resp.error is not None:
        errors.append(resp.error)
        return render_response(resp)
    if source.name not in sources_ok:
        sources_ok.append(source.name)
    resp = _without_excluded(resp, exclude)
    papers.extend(resp.papers)
    passages.extend(resp.passages)
    return render_response(resp)


def _without_excluded(resp: SearchResponse, exclude: set[str]) -> SearchResponse:
    """Drop papers on the plan's avoid list (any of their ids) and their passages."""
    if not exclude:
        return resp
    dropped = {
        p.paper_id
        for p in resp.papers
        if {normalize_paper_id(i) for i in [p.paper_id, *p.alt_ids]} & exclude
    }
    dropped |= {p.paper_id for p in resp.passages if normalize_paper_id(p.paper_id) in exclude}
    return resp.model_copy(
        update={
            "papers": [p for p in resp.papers if p.paper_id not in dropped],
            "passages": [p for p in resp.passages if p.paper_id not in dropped],
        }
    )


def merge_node(state: PlannerState, deps: MergeDeps) -> StateUpdate:
    """Merge the findings of the current pivot (all rounds) with tools.sources.dedupe.

    Everything retrieved, before any cut for the judge. Sources: failed = at least one
    search of that source failed in this pivot; ok = searched successfully and never failed
    (the two lists are disjoint; decision log D20, replaces D12). Returns
    {"literature": MergedLiterature, "lit_round": rounds completed for this pivot};
    `saturated` uses planner.saturation_min_new_papers.
    """
    plan = current_plan(state)
    pivot = plan.pivot if plan is not None else 0
    current = [f for f in state.get("findings", []) if f.pivot == pivot]
    rounds = sorted({f.round for f in current})
    last = rounds[-1] if rounds else 0
    papers, passages = dedupe(current)
    before, _ = dedupe([f for f in current if f.round < last])
    # New = canonical papers none of whose ids appeared in an earlier round (a dedupe merge
    # of an old and a new record is not new, and the count can never go negative).
    seen = {normalize_paper_id(i) for p in before for i in (p.paper_id, *p.alt_ids)}
    new_last = sum(
        1
        for p in papers
        if not seen.intersection(normalize_paper_id(i) for i in (p.paper_id, *p.alt_ids))
    )
    order = {s: i for i, s in enumerate(Source)}
    failed = sorted({e.source for f in current for e in f.errors}, key=order.__getitem__)
    sources_ok = sorted(
        {s for f in current for s in f.sources_ok} - set(failed), key=order.__getitem__
    )
    literature = MergedLiterature(
        pivot=pivot,
        rounds=len(rounds),
        papers=papers,
        passages=passages,
        sources_ok=sources_ok,
        sources_failed=failed,
        new_papers_last_round=new_last,
        saturated=new_last < deps.settings.planner.saturation_min_new_papers,
    )
    deps.sink.step_finished(
        "merge", {"papers": len(papers), "passages": len(passages)}, {"rounds": len(rounds)}
    )
    return {"literature": literature, "lit_round": len(rounds)}


def build_judge_context(state: PlannerState, deps: JudgeContextDeps) -> StateUpdate:
    """Cut MergedLiterature down to what goes into the judge prompt. Decision 1: only these
    papers count as judged.

    Papers without a passage are left out (nothing to quote). Papers are ranked by their
    best passage score (unscored last; planner.judge_paper_ranking "score") or by their best
    passage relevance from the scorer ("rerank", D42; falls back to score without a scorer
    or when it fails), ties in score-mode order (best source score, then retrieval position);
    at most planner.judge_max_papers papers with at most planner.judge_max_passages_per_paper
    passages each, best first: by reranker relevance when a scorer is injected and the paper
    has more passages than the cap, else by source score (D25).
    On the score path (also the rerank fallback) external_rank.EXTERNAL_RESERVED_SLOTS of the
    judge_max_papers slots are reserved for unscored external abstracts, chosen by BM25 against
    the plan; unused reserved slots fall back to scored papers, and chosen papers keep their
    score-order position. Rerank mode with a scorer is unchanged (it scores everything).
    Returns {"judge_context": JudgeContext}.
    """
    literature = state.get("literature")
    if literature is None:
        return {"judge_context": JudgeContext(papers=[], passages=[])}
    cfg = deps.settings.planner
    by_paper: dict[str, list[Passage]] = {}
    for p in literature.passages:
        by_paper.setdefault(p.paper_id, []).append(p)

    def score(p: Passage) -> float:
        return p.score if p.score is not None else float("-inf")

    position = {p.paper_id: i for i, p in enumerate(literature.papers)}
    candidates = [p for p in literature.papers if p.paper_id in by_paper]
    by_score = sorted(
        candidates,
        key=lambda p: (-max(score(x) for x in by_paper[p.paper_id]), position[p.paper_id]),
    )
    relevance: dict[int, float] = {}
    rescored = 0
    scorer_failed = False
    want_rerank = cfg.judge_paper_ranking == "rerank"
    if want_rerank and deps.scorer is not None:
        # Every passage is scored once; the same scores also choose the passages (D42).
        relevance, rescored, scorer_failed = _passage_relevance(
            state, deps, [by_paper[p.paper_id] for p in candidates], everything=True
        )
    paper_ranking = "score"
    if relevance:
        paper_ranking = "rerank"
        score_order = {p.paper_id: i for i, p in enumerate(by_score)}
        ranked = sorted(  # ties keep the "score"-mode order
            candidates,
            key=lambda p: (
                -max(relevance[id(x)] for x in by_paper[p.paper_id]),
                score_order[p.paper_id],
            ),
        )[: cfg.judge_max_papers]
    else:
        if want_rerank:
            paper_ranking = "score (fallback)"
            logger.warning(
                "judge_paper_ranking is rerank but no relevance scores are available "
                "(%s); papers ranked by source score",
                "scorer failed" if scorer_failed else "no scorer or no plan",
            )
        ranked = _reserve_external(by_score, by_paper, cfg.judge_max_papers, current_plan(state))
        if not scorer_failed:  # a failed scorer is not called a second time
            relevance, rescored, scorer_failed = _passage_relevance(
                state, deps, [by_paper[p.paper_id] for p in ranked]
            )
    cap = cfg.judge_max_passages_per_paper

    def passage_key(group: list[Passage]) -> Callable[[Passage], float]:
        # Relevance only for papers that need a cut (D25); the rest keep the source order.
        if len(group) > cap:
            return lambda x: -relevance.get(id(x), score(x))
        return lambda x: -score(x)

    passages = [
        x
        for p in ranked
        for x in sorted(by_paper[p.paper_id], key=passage_key(by_paper[p.paper_id]))[:cap]
    ]
    context = JudgeContext(papers=ranked, passages=passages)
    deps.sink.step_finished(
        "build_judge_context",
        {"papers": len(ranked), "passages": len(passages)},
        {
            "retrieved_papers": len(literature.papers),
            "passages_reranked": rescored,
            "passage_scorer": getattr(deps.scorer, "name", None) if rescored else None,
            "passage_scorer_failed": scorer_failed,
            "paper_ranking": paper_ranking,
        },
    )
    return {"judge_context": context}


def _reserve_external(
    by_score: list[PaperRef],
    by_paper: dict[str, list[Passage]],
    limit: int,
    plan: ResearchPlan | None,
) -> list[PaperRef]:
    """The first `limit` papers of the score order, except that up to
    external_rank.EXTERNAL_RESERVED_SLOTS of the slots go to the best unscored (external)
    papers by the BM25 proxy of external_rank. Fewer external papers: the slots stay with the
    scored ones; no external paper: exactly by_score[:limit]. Result keeps the score order."""
    external = [p for p in by_score if all(x.score is None for x in by_paper[p.paper_id])]
    if not external or len(by_score) <= limit:
        return by_score[:limit]
    reserved = external_rank.rank_external(external, by_paper, plan)[
        : min(external_rank.EXTERNAL_RESERVED_SLOTS, limit)
    ]
    keep = {p.paper_id for p in reserved}
    for p in by_score:  # the rest of the slots: score order
        if len(keep) >= limit:
            break
        keep.add(p.paper_id)
    return [p for p in by_score if p.paper_id in keep]


def _passage_relevance(
    state: PlannerState,
    deps: JudgeContextDeps,
    groups: list[list[Passage]],
    *,
    everything: bool = False,
) -> tuple[dict[int, float], int, bool]:
    """Relevance (max over idea and sub-questions) of the passages of papers that need a
    cut, keyed by id(passage), the number scored and whether the scorer failed. ({}, 0, ...)
    without a scorer or on any scorer failure (then the source scores decide, as before;
    never fails the run). D25. `everything`: score every passage, not only those of papers
    over the cap (paper ranking by relevance, D42)."""
    cap = deps.settings.planner.judge_max_passages_per_paper
    plan = current_plan(state)
    todo = [x for g in groups if everything or len(g) > cap for x in g]
    if deps.scorer is None or plan is None or not todo:
        return {}, 0, False
    queries = [plan.idea, *(q.question for q in plan.plan.sub_questions)]
    try:
        scores = deps.scorer.score(queries, todo)
        if len(scores) != len(todo):
            raise ValueError(f"scorer returned {len(scores)} scores for {len(todo)} passages")
    except Exception as exc:
        logger.warning(
            "Passage scorer failed (%s); judge passages chosen by source score",
            type(exc).__name__,
        )
        return {}, 0, True
    return {id(x): s for x, s in zip(todo, scores, strict=True)}, len(todo), False


def judge_node(state: PlannerState, deps: JudgeDeps) -> StateUpdate:
    """Novelty judge (decision 3).

    NoveltyOut via the guarded client, then validated against
    judge_context.validation_ctx() (references) and every quote checked with
    quote_check.quote_failure_reason (20..500 characters, then contracts.quote_matches)
    against its passage. Any problem -> at most ONE judge-level
    retry in total, naming the problems. After it:
    - references still invalid -> no assessment, status FAILED (partial report);
    - quotes still failing -> recorded in failed_quotes (label: UNVERIFIED if none left);
    - a verdict / uncovered_dimension conflict (NoveltyOut.dimension_conflict) is a retry
      problem line too; if it survives, the verdict is kept (no forced flip) and the text is
      in the step event meta "dimension_conflict" (the critic recomputes it, check J1).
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
    system, user = judge_prompt(deps.prompts, plan, context)
    out, update = guarded_node_call(state, deps.llm, "judge", NoveltyOut, system, user)
    calls: list[LLMCall] = list(update["llm_calls"])
    if out is None:
        return _judge_stop(deps, calls, update["status"], update)
    check = _check_judgement(out, context)
    retries = 0
    status: RunStatus | None = None
    retry_failure: StateUpdate | None = None
    if check.problems:
        retry_state = {**state, "llm_calls": [*state.get("llm_calls", []), *calls]}
        history = [
            AIMessage(content=out.model_dump_json()),
            HumanMessage(content=judge_retry_message(deps.prompts, check.problems)),
        ]
        out2, update2 = guarded_node_call(
            retry_state,  # type: ignore[arg-type]
            deps.llm,
            "judge",
            NoveltyOut,
            system,
            user,
            history,
        )
        calls += update2["llm_calls"]
        if out2 is not None:
            retries = 1
            check = _check_judgement(out2, context)
        else:
            status = update2["status"]
            retry_failure = update2
    if check.judgement is None:
        return _judge_stop(deps, calls, status or RunStatus.FAILED, retry_failure)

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
        {
            "retries": retries,
            "failed_quotes": len(check.failed_quotes),
            "failed_quote_reasons": check.reasons,
            "dimension_conflict": check.conflict,
            **failure_meta(retry_failure),
        },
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
    reasons: list[str] = field(default_factory=list)  # "<passage_id>: <reason>", for the event
    conflict: str | None = (
        None  # NoveltyOut.dimension_conflict(): a problem line, kept if it survives
    )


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
    failed: list[QuoteOut] = []
    problems: list[str] = []
    reasons: list[str] = []
    for cw in judgement.closest_work:
        for q in cw.quotes:
            why = quote_failure_reason(q.quote, texts[q.passage_id])
            if why is None:
                continue
            failed.append(q)
            if why == REASON_NOT_VERBATIM:
                problems.append(f'passage {q.passage_id}: quote {why}: "{q.quote}"')
            else:  # a length violation: never echo a long quote in full
                shown = q.quote if len(q.quote) <= 80 else q.quote[:80] + "..."
                problems.append(f'passage {q.passage_id}: quote {why}: "{shown}"')
            reasons.append(f"{q.passage_id}: {why}")
    conflict = judgement.dimension_conflict()
    if conflict is not None:
        problems.append(conflict)
    return _JudgementCheck(judgement, failed, problems, reasons, conflict)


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


def _judge_stop(
    deps: JudgeDeps,
    calls: list[LLMCall],
    status: RunStatus,
    failed: StateUpdate | None = None,
) -> StateUpdate:
    deps.sink.step_finished("judge", None, {"status": str(status), **failure_meta(failed)})
    return {"llm_calls": calls, "status": status}


def designer_node(state: PlannerState, deps: DesignerDeps) -> StateUpdate:
    """Experiment designer. Template comes from contracts.template_for(plan topic), never
    from the LLM. LLM output: DesignOut, then (if a template exists) a config validated
    against TEMPLATES[template].llm_json_schema(). The estimate comes from
    experiments.compute_estimate. On revision, uses the critic report and Gate 2 feedback.

    Both calls are guarded. The config schema is designer_config.config_out_model: a
    validation failure is a parse failure, retried once with the error named (llm.py) and
    then status FAILED. FIXED_FIELDS are set by code. No template: prose-only, config None.
    No estimate without deps.estimate_coefficients.

    Returns {"design": ExperimentDesign, "llm_calls": [...]} (+ "status" on a stop, then no
    "design").
    """
    plan = current_plan(state)
    assessment = assessment_for(state, plan)
    if plan is None or assessment is None:  # routing never sends a run without them here
        raise RuntimeError("designer_node needs a plan and an assessment")
    revision = state.get("revisions", 0)
    template = template_for(plan.plan.topic)
    deps.sink.step_started("designer", "Experiment designer", {"template": template})
    extra: dict[str, Any] = {}
    if revision > 0:
        extra = {
            "critic": state.get("critic"),
            "gate2": state.get("gate2"),
            "previous": state.get("design"),
        }

    def stop(calls: list[LLMCall], failed: StateUpdate) -> StateUpdate:
        status = failed["status"]
        deps.sink.step_finished("designer", None, {"status": str(status), **failure_meta(failed)})
        return {"llm_calls": calls, "status": status}

    system, user = designer_prompt(deps.prompts, plan, assessment, template=template, **extra)
    prose, update = guarded_node_call(state, deps.llm, "designer", DesignOut, system, user)
    calls: list[LLMCall] = list(update["llm_calls"])
    if prose is None:
        return stop(calls, update)

    config: ExperimentConfig | None = None
    if template is not None:
        system, user = designer_prompt(
            deps.prompts, plan, assessment, template=template, design=prose, **extra
        )
        schema = config_out_model(template)
        mid_state = {**state, "llm_calls": [*state.get("llm_calls", []), *calls]}
        out, update2 = guarded_node_call(
            mid_state,  # type: ignore[arg-type]
            deps.llm,
            "designer",
            schema,
            system,
            user,
        )
        calls += update2["llm_calls"]
        if out is None:
            return stop(calls, update2)
        config = finalize_config(template, out)

    estimate = None
    if config is not None and deps.estimate_coefficients is not None:
        estimate = compute_estimate(config, deps.estimate_coefficients)
    design = ExperimentDesign(
        revision=revision,
        topic=plan.plan.topic,
        template=template,
        design=prose,
        config=config,
        estimate=estimate,
    )
    deps.sink.step_finished(
        "designer",
        {"template": template, "has_config": config is not None},
        {"revision": revision, "estimate": estimate is not None},
    )
    return {"design": design, "llm_calls": calls}


NO_REVISIONS_LEFT = "No revisions left: revise is not available. Choose approve or stop."


def critic_node(
    state: PlannerState,
    deps: CriticDeps,
    coefficients: EstimateCoefficients | None = None,
) -> StateUpdate:
    """Run every deterministic check of critic_checks, then O3 (the LLM overclaiming check,
    overclaim.py, D36) and store CriticReport(revision=state revisions, findings).

    O3 findings are warnings and never route. If O3 fails or is skipped for budget the run
    goes on: the report carries overclaim_status ("ok", "failed" or "skipped_budget";
    overclaim.critic_warnings derives the warnings) and the LLMCalls are returned in
    "llm_calls". Each pass builds its own report and status. Raises RuntimeError without a
    design or without an assessment for the current plan (D45), before any check runs.

    `coefficients` are the ones the designer used (cpu_hours_limit_local for C2).
    When the report needs a redesign and revisions are left, the node increments `revisions`
    (after_critic then routes to the designer); the report keeps the revision it was made
    at. Assessment blockers never increment.
    """
    deps.sink.step_started("critic", "Critic", None)
    design = state.get("design")
    if design is None:  # routing never sends a run without a design here
        raise RuntimeError("critic_node needs a design")
    assessment = assessment_for(state, current_plan(state))
    if assessment is None:  # only designer routes here and it needs one (D45)
        raise RuntimeError("critic_node needs an assessment")
    revisions = state.get("revisions", 0)
    findings: list[CriticFinding] = []
    context = state.get("judge_context")
    if context is not None:
        findings += critic_checks.check_quote_match(assessment, context)
    findings += critic_checks.check_dimension_conflict(assessment)
    findings += critic_checks.check_baseline(design)
    findings += critic_checks.check_seeds(design)
    findings += critic_checks.check_sample_size(design)
    limit = coefficients.cpu_hours_limit_local if coefficients is not None else None
    findings += critic_checks.check_budget(design, limit)
    findings += critic_checks.check_template_runnable(design)
    findings += critic_checks.check_overclaiming(design)
    o3 = overclaim.run_overclaim_check(state, deps, assessment, design)
    findings += o3.findings
    report = CriticReport(revision=revisions, findings=findings, overclaim_status=o3.status)
    update: StateUpdate = {"critic": report}
    if o3.calls:
        update["llm_calls"] = o3.calls
    if report.needs_redesign and revisions < MAX_REVISIONS:
        update["revisions"] = revisions + 1
    deps.sink.step_finished(
        "critic",
        {"n_findings": len(findings), "blocked": report.blocked},
        {"revision": revisions, "redesign": "revisions" in update},
    )
    return update


def gate2_node(state: PlannerState, deps: Gate2Deps) -> StateUpdate:
    """HITL Gate 2: interrupt() with a Gate2Request (assessment, design, critic report,
    revisions left) and resume with a Gate2Decision.

    A rejected resume value (fails Gate2Decision validation, None included, or revise with
    no revisions left) re-interrupts with the same request plus `error` (field names and
    messages only); it never routes.
    - approve: {"gate2"}.
    - revise: {"gate2", "revisions" + 1 (never above MAX_REVISIONS)}; after_gate2 routes to
      the designer, which reads the feedback as spotlighted data.
    - stop: {"gate2", status STOPPED_BY_USER}.
    """
    assessment = assessment_for(state, current_plan(state))
    design = state.get("design")
    if assessment is None or design is None:  # routing never sends a run without them here
        raise RuntimeError("gate2_node needs an assessment and a design")
    revisions = state.get("revisions", 0)
    critic = state.get("critic") or CriticReport(revision=revisions, findings=[])
    request = Gate2Request(
        assessment=assessment,
        design=design,
        critic=critic,
        revisions_left=max(0, MAX_REVISIONS - revisions),
    )
    shown = request.model_dump(mode="json")
    shown["warnings"] = overclaim.critic_warnings(critic)
    deps.sink.step_started("gate2", "Gate 2", shown)

    while True:
        decision, error = _parse_gate2(interrupt(request), request)
        if decision is not None:
            break
        logger.info("gate2: resume value rejected: %s", error)
        request = Gate2Request(
            assessment=assessment,
            design=design,
            critic=critic,
            revisions_left=request.revisions_left,
            error=error,
        )

    update: StateUpdate = {"gate2": decision}
    if decision.action == "revise":
        update["revisions"] = min(revisions + 1, MAX_REVISIONS)
    elif decision.action == "stop":
        update["status"] = RunStatus.STOPPED_BY_USER
    deps.sink.step_finished("gate2", decision.model_dump(mode="json"))
    return update


def _parse_gate2(raw: Any, request: Gate2Request) -> tuple[Gate2Decision | None, str | None]:
    """(decision, None) if `raw` is acceptable for `request`, else (None, error message)."""
    if isinstance(raw, Gate2Decision):
        decision = raw
    else:
        try:
            decision = Gate2Decision.model_validate(raw)
        except ValidationError as exc:
            return None, _validation_message(exc, "Gate 2")
    if decision.action == "revise" and request.revisions_left == 0:
        return None, NO_REVISIONS_LEFT
    return decision, None


_STATUS_WARNINGS = {
    RunStatus.BUDGET_EXHAUSTED: "Run budget exhausted: this is a partial report.",
    RunStatus.FAILED: "An LLM call failed after retries: this is a partial report.",
}


def writer_node(state: PlannerState, deps: WriterDeps) -> StateUpdate:
    """Deterministic writer, no LLM and no WriterOut model.

    Assembles the ResearchReport from state (plans, assessment, design, critic, cost and
    call count from llm_calls, warnings). A run that reaches the writer still RUNNING is
    COMPLETED; any other status is kept. The verdict text is NoveltyAssessment.label, never
    reworded. Markdown is not stored in state (no contract field): callers render it from the
    report with report_markdown.render_report_markdown.

    Returns {"report": ResearchReport, "status": final status}.
    """
    deps.sink.step_started("writer", "Writer", None)
    status = RunStatus.COMPLETED if is_running(state) else state["status"]
    warnings = [w for s, w in _STATUS_WARNINGS.items() if s == status]
    warnings += overclaim.critic_warnings(state.get("critic"))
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


GuardedPhase = Literal["literature", "judge", "design"]


def budget_guard(state: PlannerState, deps: BudgetGuardDeps, *, phase: GuardedPhase) -> StateUpdate:
    """Graceful routing checkpoint before a phase (literature, judge). It is NOT the hard
    stop: that is llm_client.guarded_call / guarded_messages_call, which refuses any single
    LLM attempt that could overshoot.

    remaining = state["budget_usd"] - contracts.spent_usd(state). When the phase's estimate
    (phase_estimate_usd) does not fit, the phase is not started: status BUDGET_EXHAUSTED,
    and the graph routes to the writer for a partial report.

    Returns {} while the phase fits.
    """
    step = f"budget_guard:{phase}"
    deps.sink.step_started(step, "Budget check", {"phase": phase})
    fits, estimate, remaining = phase_fits(state, deps, phase)
    deps.sink.step_finished(
        step, {"fits": fits}, {"estimate_usd": estimate, "remaining_usd": remaining}
    )
    if fits:
        return {}
    logger.info("budget_guard: %s skipped (needs $%.4f, $%.4f left)", phase, estimate, remaining)
    return {"status": RunStatus.BUDGET_EXHAUSTED}


def phase_fits(
    state: PlannerState, deps: BudgetGuardDeps, phase: GuardedPhase
) -> tuple[bool, float, float]:
    """(fits, estimate_usd, remaining_usd) of a phase; the same test as `budget_guard`,
    without events or status (build_graph asks it before another literature round)."""
    limit = state.get("budget_usd", 0.0)
    spent = spent_usd(state)
    estimate = phase_estimate_usd(state, deps, phase)
    return fits_budget(spent, estimate, limit), estimate, limit - spent


def phase_estimate_usd(state: PlannerState, deps: BudgetGuardDeps, phase: GuardedPhase) -> float:
    """Worst-case cost of a phase, per decision 4.

    literature: for each of the first MAX_WORKERS sub-questions, worker_max_tool_calls steps
    at the worst-case cost of that worker's first step (prompt incl. tool schemas, plus the
    full output cap). Later steps carry tool results too; the output cap dominates at
    current prices and each worker's hard stop covers the rest (decision log D6).
    judge: one attempt plus one retry at the worst-case cost of the real judge prompt
    (judge context already built); the retry prompt also carries the rejected answer (at most
    max_tokens) and the retry turn.
    """
    plan = current_plan(state)
    if plan is None:
        return 0.0
    if phase == "literature":
        w = deps.worker_llm
        total = 0.0
        for q in plan.plan.sub_questions[:MAX_WORKERS]:
            system, user = worker_prompt(deps.prompts, q)
            messages = [SystemMessage(content=system), HumanMessage(content=user)]
            step = worst_case_cost(messages_prompt_tokens(w, messages), w.max_tokens, w.price)
            total += deps.settings.planner.worker_max_tool_calls * step
        return total
    if phase == "design":
        return _design_estimate_usd(state, deps, plan)
    context = state.get("judge_context")
    if context is None:
        return 0.0
    j = deps.judge_llm
    system, user = judge_prompt(deps.prompts, plan, context)
    tokens = structured_prompt_tokens(j, NoveltyOut, system, user)
    total = worst_case_cost(tokens, j.max_tokens, j.price)
    # retry: the first prompt, the rejected answer (bounded by max_tokens) and the retry turn
    retry_turn = j.count_tokens(judge_retry_message(deps.prompts, []))
    retry_tokens = tokens + j.max_tokens + retry_turn
    return total + MAX_JUDGE_RETRIES * worst_case_cost(retry_tokens, j.max_tokens, j.price)


def _design_estimate_usd(state: PlannerState, deps: BudgetGuardDeps, plan: ResearchPlan) -> float:
    """design: the prose call and (with a template) the config call, each at the worst-case
    cost of the real prompt, two attempts each (llm.py's one parse retry). The config call's
    prompt also carries the prose, bounded by the output cap."""
    d = deps.designer_llm
    assessment = assessment_for(state, plan)
    if d is None:
        raise ValueError("BudgetGuardDeps.designer_llm is required when planner.design_enabled")
    if assessment is None:
        return 0.0
    template = template_for(plan.plan.topic)
    extra: dict[str, Any] = {}
    if state.get("revisions", 0) > 0:
        extra = {
            "critic": state.get("critic"),
            "gate2": state.get("gate2"),
            "previous": state.get("design"),
        }
    system, user = designer_prompt(deps.prompts, plan, assessment, template=template, **extra)
    total = 2 * worst_case_cost(
        structured_prompt_tokens(d, DesignOut, system, user), d.max_tokens, d.price
    )
    if template is not None:
        schema = config_out_model(template)
        tokens = structured_prompt_tokens(d, schema, system, user) + d.max_tokens
        total += 2 * worst_case_cost(tokens, d.max_tokens, d.price)
    return total
