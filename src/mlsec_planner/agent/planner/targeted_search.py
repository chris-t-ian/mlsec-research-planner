"""Targeted in-paper search: look for the idea's named targets inside the closest papers.

After the judge says PARTIALLY_DONE with an uncovered "target" dimension, the closest local-KB
papers are searched for each target term (hybrid dense + BM25, restricted to that paper, no
LLM stage). New chunks go into the judge context for one second judge pass.

Search arguments are the plan's target_terms, which the planner node already filtered against
the idea text (target_terms.py); nothing here takes an argument from retrieved text.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from langgraph.types import Command

from mlsec_planner.agent.planner import nodes
from mlsec_planner.agent.planner.deps import BudgetGuardDeps, JudgeDeps, TargetedSearchDeps
from mlsec_planner.agent.planner.llm_client import failure_meta
from mlsec_planner.agent.planner.target_terms import filter_target_terms, normalize
from mlsec_planner.agent.planner.views import current_assessment
from mlsec_planner.contracts import (
    JudgeContext,
    NoveltyAssessment,
    Passage,
    PlannerState,
    Source,
    Verdict,
    current_plan,
)
from mlsec_planner.generation.prompts import sanitize_source_text
from mlsec_planner.ingest.index import ChunkMeta
from mlsec_planner.models import ScoredChunk
from mlsec_planner.retrieval.query_translation import QueryGroup
from mlsec_planner.retrieval.retrievers import fuse, retrieve_lists
from mlsec_planner.tools.sources.ids import arxiv_paper_id, local_paper_id

logger = logging.getLogger(__name__)

MAX_PAPERS = 2  # closest_work entries (in the local KB) that are searched
MAX_TERMS = 4
PER_QUERY = 2  # chunks kept per (paper, term)
FETCH_K = 10  # candidates per retriever before fusion
MAX_PASSAGE_CHARS = 4000  # contracts.Passage.text max_length


def targeted_terms(state: PlannerState) -> list[str]:
    """The plan's target terms that occur in the idea (checked again here; max MAX_TERMS)."""
    plan = current_plan(state)
    if plan is None:
        return []
    kept, _ = filter_target_terms(plan.plan.target_terms, plan.idea)
    return kept[:MAX_TERMS]


def should_search(state: PlannerState) -> bool:
    """Trigger: PARTIALLY_DONE for the current plan, uncovered_dimension "target" and at least
    one grounded target term. ("No search yet for this plan" is a property of the graph: the
    second judge pass routes on without coming back here.)"""
    assessment = current_assessment(state)
    if assessment is None:
        return False
    j = assessment.judgement
    return (
        j.verdict == Verdict.PARTIALLY_DONE
        and j.uncovered_dimension == "target"
        and bool(targeted_terms(state))
    )


@dataclass
class SearchOutcome:
    passages: list[Passage] = field(default_factory=list)
    papers_searched: list[str] = field(default_factory=list)
    skipped_external: list[str] = field(default_factory=list)
    skipped_no_chunks: list[str] = field(default_factory=list)
    terms: list[str] = field(default_factory=list)
    unavailable: bool = False


def _passage(hit: ScoredChunk, paper_id: str) -> Passage | None:
    c = hit.chunk
    text = sanitize_source_text(c.text).strip()
    if not text:
        return None
    if len(text) > MAX_PASSAGE_CHARS:
        text = text[:MAX_PASSAGE_CHARS].rstrip()
    suffix = c.id.removeprefix(f"{c.arxiv_id}:")
    return Passage(
        passage_id=f"{paper_id}#{suffix}",
        paper_id=paper_id,
        kind="chunk",
        text=text,
        section=c.section,
        source=Source.LOCAL_KB,
        score=hit.score,
    )


def _raw_ids(metadata: list[ChunkMeta]) -> dict[str, list[str]]:
    """Canonical paper id -> raw arxiv_id strings of its chunks in the index."""
    out: dict[str, list[str]] = {}
    for m in metadata:
        pid = arxiv_paper_id(m.arxiv_id) or local_paper_id(m.arxiv_id)
        if pid is not None and m.arxiv_id not in out.setdefault(pid, []):
            out[pid].append(m.arxiv_id)
    return out


def run_targeted_search(
    deps: TargetedSearchDeps,
    closest_paper_ids: list[str],
    in_kb: dict[str, bool],
    terms: list[str],
    context: JudgeContext,
) -> SearchOutcome:
    """Search the first MAX_PAPERS closest papers that are in the local KB for each term.
    Passages already in the judge context (by id or text) and duplicates are dropped."""
    out = SearchOutcome(terms=terms[:MAX_TERMS])
    chosen: list[str] = []
    for pid in closest_paper_ids:
        if len(chosen) >= MAX_PAPERS:
            break
        if pid in chosen or pid in out.skipped_external:
            continue
        if not in_kb.get(pid, False):
            out.skipped_external.append(pid)  # external-only: no chunks to search
        else:
            chosen.append(pid)
    retrieval = deps.retrieval
    if retrieval is None or not chosen or not out.terms:
        out.unavailable = retrieval is None
        return out
    index = retrieval.index
    try:
        raw = _raw_ids(index.metadata())
        seen_ids = {p.passage_id for p in context.passages}
        seen_text = {normalize(p.text) for p in context.passages}
        for pid in chosen:
            ids = raw.get(pid)
            if not ids:
                out.skipped_no_chunks.append(pid)
                continue
            out.papers_searched.append(pid)
            idset = frozenset(ids)
            where: dict[str, Any] = (
                {"arxiv_id": {"$eq": ids[0]}} if len(ids) == 1 else {"arxiv_id": {"$in": ids}}
            )
            for term in out.terms:
                group = QueryGroup(rerank_query=term, text_queries=[term])
                lists = retrieve_lists(
                    "hybrid", index, group, FETCH_K, where, lambda m, s=idset: m.arxiv_id in s
                )
                hits = [h for h in fuse(lists, retrieval.rrf_k) if h.chunk.arxiv_id in idset]
                for hit in hits[:PER_QUERY]:
                    passage = _passage(hit, pid)
                    if passage is None:
                        continue
                    key = normalize(passage.text)
                    if passage.passage_id in seen_ids or key in seen_text:
                        continue
                    seen_ids.add(passage.passage_id)
                    seen_text.add(key)
                    out.passages.append(passage)
    except Exception:
        # never fails the run: no new passages, the first assessment stands
        logger.exception("targeted search failed; continuing with the first assessment")
        out.passages = []
        out.unavailable = True
    return out


SECOND_BUDGET_NODE = "budget_judge_2"


def _summary(a: NoveltyAssessment) -> dict[str, Any]:
    j = a.judgement
    return {
        "verdict": j.verdict.value,
        "uncovered_dimension": j.uncovered_dimension,
        "confidence": a.confidence,
        "quote_passage_ids": [q.passage_id for cw in j.closest_work for q in cw.quotes],
        "failed_quotes": len(a.failed_quotes),
    }


def targeted_search_node(
    state: PlannerState, deps: TargetedSearchDeps, *, route: Callable[[PlannerState], str]
) -> Command[str]:
    """Search, add new passages to the judge context and go on to the second judge pass
    (budget guard first). Nothing new (or no index): `route(state)`, the normal routing after
    the judge, with the first assessment untouched."""
    context = state.get("judge_context")
    assessment = current_assessment(state)
    if context is None or assessment is None:  # should_search guarantees both
        return Command(goto=route(state))
    terms = targeted_terms(state)
    closest = [cw.paper_id for cw in assessment.judgement.closest_work]
    deps.sink.step_started(
        "targeted_search", "Targeted search", {"terms": terms, "closest": closest}
    )
    outcome = run_targeted_search(
        deps, closest, {p.paper_id: p.in_local_kb for p in context.papers}, terms, context
    )
    deps.sink.step_finished(
        "targeted_search",
        {
            "terms": outcome.terms,
            "papers": outcome.papers_searched,
            "chunks_added": len(outcome.passages),
            "passage_ids": [p.passage_id for p in outcome.passages],
        },
        {
            "skipped_external_only": outcome.skipped_external,
            "skipped_no_chunks": outcome.skipped_no_chunks,
            "index_unavailable": outcome.unavailable,
            "second_judge_pass": bool(outcome.passages),
        },
    )
    if not outcome.passages:
        return Command(goto=route(state))
    new_context = JudgeContext(
        papers=context.papers, passages=[*context.passages, *outcome.passages]
    )
    return Command(update={"judge_context": new_context}, goto=SECOND_BUDGET_NODE)


def budget_second_pass_node(
    state: PlannerState,
    deps: BudgetGuardDeps,
    *,
    route: Callable[[PlannerState], str],
) -> Command[str]:
    """Budget guard for the second judge pass. Unlike budget_guard it never sets a status:
    when the pass does not fit, the first assessment stands and the run goes on as if the
    pass had not run (`route`); the next phase's own guard decides about the budget."""
    deps.sink.step_started("budget_guard:judge", "Budget check", {"phase": "judge"})
    fits, estimate, remaining = nodes.phase_fits(state, deps, "judge")
    deps.sink.step_finished(
        "budget_guard:judge",
        {"fits": fits},
        {"estimate_usd": estimate, "remaining_usd": remaining},
    )
    if fits:
        return Command(goto="judge_2")
    reason = "budget: the second judge pass does not fit; first assessment kept"
    logger.warning("targeted search: %s", reason)
    deps.sink.step_started("judge_second_pass", "Novelty judge, second pass", None)
    deps.sink.step_finished(
        "judge_second_pass", None, {"warning": reason, "replaced": False, "skipped": "budget"}
    )
    return Command(goto=route(state))


def judge_second_pass_node(state: PlannerState, deps: JudgeDeps) -> nodes.StateUpdate:
    """The real judge node, once more, on the extended context. Its assessment replaces the
    first one in the state (PlannerState holds one assessment per run; no contract change);
    the first is kept in this step's events (and in the checkpoint history).

    A failed second pass (no assessment) keeps the first assessment and does not change the
    run status; only its LLM calls (cost) are kept. A warning event names the reason."""
    first = current_assessment(state)
    first_summary = _summary(first) if first is not None else None
    context = state.get("judge_context")
    deps.sink.step_started(
        "judge_second_pass",
        "Novelty judge, second pass",
        {"first_assessment": first_summary, "passages": len(context.passages) if context else 0},
    )
    update = nodes.judge_node(state, deps)
    second = update.get("assessment")
    meta: dict[str, Any] = {"first_assessment": first_summary, "replaced": second is not None}
    if second is None:
        status = update.get("status")
        reason = f"second judge pass failed ({status}); first assessment kept"
        logger.warning("targeted search: %s", reason)
        meta |= {"warning": reason, **failure_meta(update)}
        update = {k: v for k, v in update.items() if k != "status"}
    deps.sink.step_finished("judge_second_pass", _summary(second) if second else None, meta)
    return update
