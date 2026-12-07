"""Cross-encoder reranking (default model: BAAI/bge-reranker-base, from settings).

The reranker reads ``query + chunk`` within ``retrieval.reranker_max_length`` reranker tokens.
The query is cut to ``retrieval.reranker_query_max_tokens`` first, so a long query cannot crowd
out the chunk; the startup check keeps ``chunking.max_tokens`` within the rest
(:func:`reranker_chunk_budget`). That limit counts embedding-model tokens; the reranker's
tokenizer counts more on some text, so a few chunks still lose their tail (accepted).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any, Protocol

from mlsec_planner.config import RetrievalConfig
from mlsec_planner.models import ScoredChunk

logger = logging.getLogger(__name__)

# <s> query </s></s> chunk </s> for XLM-RoBERTa cross-encoders such as bge-reranker-base.
PAIR_SPECIAL_TOKENS = 4


class RerankError(RuntimeError):
    """The reranker model could not be loaded or failed to score."""


class Reranker(Protocol):
    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        """Relevance score per text (higher = more relevant). Raise RerankError on failure."""
        ...


def reranker_chunk_budget(cfg: RetrievalConfig) -> int:
    """Reranker tokens left for a chunk: max length minus special tokens and the query cap."""
    return cfg.reranker_max_length - PAIR_SPECIAL_TOKENS - cfg.reranker_query_max_tokens


def truncate_query(query: str, tokenizer: Any, max_tokens: int) -> str:
    """``query`` cut to at most ``max_tokens`` tokens of ``tokenizer`` (a Hugging Face fast
    tokenizer, special tokens not counted), at a token boundary; unchanged if it fits."""
    backend = tokenizer.backend_tokenizer
    enc = backend.encode(query, add_special_tokens=False)
    if len(enc.ids) <= max_tokens:
        return query
    keep = max_tokens
    while keep > 0:
        cut = query[: enc.offsets[keep - 1][1]].rstrip()
        # Re-tokenizing a prefix can merge differently; shrink until it fits.
        if len(backend.encode(cut, add_special_tokens=False).ids) <= max_tokens:
            logger.debug("Reranker query cut from %d to %d tokens", len(enc.ids), keep)
            return cut
        keep -= 1
    return ""


class CrossEncoderReranker:
    """sentence-transformers CrossEncoder, loaded on first use."""

    def __init__(
        self,
        model_name: str = "BAAI/bge-reranker-base",
        max_length: int = 512,
        batch_size: int = 16,
        device: str | None = None,
        query_max_tokens: int = 64,
    ) -> None:
        self.model_name = model_name
        self._max_length = max_length
        self._query_max_tokens = query_max_tokens
        self._batch_size = batch_size
        self._device = device
        self._model: Any = None

    @classmethod
    def from_config(cls, cfg: RetrievalConfig) -> CrossEncoderReranker:
        return cls(
            cfg.reranker_model,
            cfg.reranker_max_length,
            cfg.reranker_batch_size,
            query_max_tokens=cfg.reranker_query_max_tokens,
        )

    def _load(self) -> Any:
        if self._model is None:
            try:
                from sentence_transformers import CrossEncoder  # heavy import: torch

                logger.info("Loading reranker model %s", self.model_name)
                self._model = CrossEncoder(
                    self.model_name, max_length=self._max_length, device=self._device
                )
            except Exception as exc:  # download / load failures
                raise RerankError(f"Cannot load reranker {self.model_name}") from exc
        return self._model

    def warm_up(self) -> None:
        self._load()

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []
        model = self._load()
        try:
            query = truncate_query(query, model.tokenizer, self._query_max_tokens)
            scores = model.predict(
                [(query, t) for t in texts],
                batch_size=self._batch_size,
                show_progress_bar=False,
                convert_to_numpy=True,
            )
        except Exception as exc:
            raise RerankError("Reranker failed to score candidates") from exc
        return [float(s) for s in scores]


def rerank_text(hit: ScoredChunk) -> str:
    c = hit.chunk
    return f"{c.section}\n{c.text}" if c.section else c.text


def rerank(query: str, hits: Sequence[ScoredChunk], reranker: Reranker) -> list[ScoredChunk]:
    """Reorder ``hits`` by cross-encoder score; the score is added as ``stage_scores['rerank']``."""
    scores = reranker.score(query, [rerank_text(h) for h in hits])
    if len(scores) != len(hits):
        raise RerankError("Reranker returned the wrong number of scores")
    order = sorted(range(len(hits)), key=lambda i: (-scores[i], i))
    return [
        hits[i].model_copy(
            update={
                "score": scores[i],
                "rank": rank,
                "source": "rerank",
                "stage_scores": {**hits[i].stage_scores, "rerank": scores[i]},
            }
        )
        for rank, i in enumerate(order, start=1)
    ]


__all__ = [
    "PAIR_SPECIAL_TOKENS",
    "CrossEncoderReranker",
    "RerankError",
    "Reranker",
    "rerank",
    "rerank_text",
    "reranker_chunk_budget",
    "truncate_query",
]
