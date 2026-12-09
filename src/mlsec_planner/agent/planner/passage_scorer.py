"""Passage relevance for the judge context (decision D25).

`Passage.score` comes from different queries and sources and is not comparable across
passages, so the per-paper cut in `build_judge_context` ranks by a cross-encoder score
against the idea and its sub-questions instead.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from mlsec_planner.contracts import Passage
from mlsec_planner.retrieval.rerank import Reranker


class PassageScorer(Protocol):
    name: str

    def score(self, queries: list[str], passages: list[Passage]) -> list[float]:
        """One relevance score per passage (higher = more relevant): the maximum over
        `queries`. Raises on failure; the caller falls back to the source scores."""
        ...


class RerankerPassageScorer:
    """Local cross-encoder (retrieval.rerank), no LLM, no network. Scores the sanitized
    text already in the Passage. The model loads on the first call, once per instance."""

    def __init__(self, reranker: Reranker, name: str = "cross-encoder") -> None:
        self._reranker = reranker
        self.name = name

    def score(self, queries: list[str], passages: list[Passage]) -> list[float]:
        if not passages or not queries:
            return [0.0] * len(passages)
        texts = [p.text for p in passages]
        per_query = [self._reranker.score(q, texts) for q in queries]
        return [max(col) for col in zip(*per_query, strict=True)]


def queries_for(idea: str, questions: Sequence[str]) -> list[str]:
    return [idea, *questions]
