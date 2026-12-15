"""Relevance proxy for external (unscored) papers in build_judge_context.

Abstract-only papers from arXiv/OpenAlex carry no passage score and would always rank behind
every local-KB paper. A few judge slots are reserved for the best of them, chosen here by BM25
of the paper (title and abstract text) against the plan (idea, sub-questions, key terms, target
terms). Pure code: no LLM, no model, deterministic. The paper text is UNTRUSTED DATA: it is only
tokenised and counted, never interpreted and never passed on.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from rank_bm25 import BM25Okapi

from mlsec_planner.contracts import PaperRef, Passage, ResearchPlan

# Slots of judge_max_papers reserved for the best unscored papers (measured, see
# docs/proposals/2026-12-15-dev05-context-drop.md). Unused slots go to scored papers.
EXTERNAL_RESERVED_SLOTS = 5

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    {"a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for", "from"}
    | {"has", "have", "how", "in", "is", "it", "its", "of", "on", "or", "that", "the", "their"}
    | {"this", "to", "was", "were", "what", "when", "which", "with", "without", "whether"}
)


def tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP and len(t) > 1]


def plan_query(plan: ResearchPlan) -> list[str]:
    p = plan.plan
    parts = [plan.idea, *(q.question for q in p.sub_questions), *p.key_terms, *p.target_terms]
    return tokens(" ".join(parts))


def rank_external(
    papers: Sequence[PaperRef], passages: dict[str, list[Passage]], plan: ResearchPlan | None
) -> list[PaperRef]:
    """`papers` (retrieval order) sorted by BM25 relevance to the plan, best first; ties keep
    retrieval order. Without a plan or a query the retrieval order is returned."""
    if plan is None or len(papers) < 2:
        return list(papers)
    query = plan_query(plan)
    docs = [
        tokens(" ".join([p.title, *(x.text for x in passages.get(p.paper_id, []))])) for p in papers
    ]
    if not query or not any(docs):
        return list(papers)
    scores = BM25Okapi([d or [""] for d in docs]).get_scores(query)
    order = sorted(range(len(papers)), key=lambda i: (-round(float(scores[i]), 9), i))
    return [papers[i] for i in order]
