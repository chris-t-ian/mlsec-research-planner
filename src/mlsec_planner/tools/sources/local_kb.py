"""Local knowledge base (Chroma + BM25 index) as a literature source.

Search runs through the existing :func:`~mlsec_planner.retrieval.strategies.retrieve` with
``RetrievalDeps(llm=None)`` and a strategy without LLM stages, so this source can never make
a paid call. Topic and year filters are applied by wrapping the index (``_FilteredIndex``),
not by changing ``retrieve``.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

from mlsec_planner.config import Settings
from mlsec_planner.contracts import (
    PaperRef,
    Passage,
    SearchRequest,
    SearchResponse,
    Source,
    ToolError,
)
from mlsec_planner.generation.prompts import sanitize_source_text
from mlsec_planner.ingest.index import ChunkIndexError, ChunkMeta
from mlsec_planner.models import ScoredChunk
from mlsec_planner.retrieval.retrievers import SearchIndex
from mlsec_planner.retrieval.strategies import (
    RetrievalDeps,
    RetrievalError,
    StrategyConfig,
    get_strategy,
    retrieve,
    with_top_k,
)
from mlsec_planner.tools.sources.ids import arxiv_paper_id, local_paper_id

logger = logging.getLogger(__name__)

MAX_PASSAGE_CHARS = 4000  # contracts.Passage.text max_length

FilterMode = Literal["off", "filtered", "fallback_unfiltered"]


@dataclass
class LocalKBDeps:
    settings: Settings
    retrieval: RetrievalDeps | None  # None: search answers with a ToolError (no index)


class LocalKBConfigError(ValueError):
    """The configured strategy could make LLM calls (or does not exist)."""


def check_llm_free(strategy: StrategyConfig) -> StrategyConfig:
    """Refuse strategies with LLM stages (query translation or self-query filters)."""
    if strategy.query_translation != "none" or strategy.use_filters:
        raise LocalKBConfigError(
            f"strategy {strategy.name!r} has LLM stages (query_translation="
            f"{strategy.query_translation!r}, use_filters={strategy.use_filters}); "
            "sources.local_kb.strategy must be LLM-free"
        )
    return strategy


# --------------------------------------------------------------------------- index adapter


def _and(a: dict[str, Any] | None, b: dict[str, Any] | None) -> dict[str, Any] | None:
    if a is None or b is None:
        return a or b
    return {"$and": [a, b]}


class _FilteredIndex:
    """SearchIndex that adds a fixed topic / year filter to every dense and BM25 search."""

    def __init__(self, base: SearchIndex, topic: str | None, year_from: int | None) -> None:
        self.base = base
        self.topic = topic
        self.year_from = year_from
        clauses: list[dict[str, Any]] = []
        if topic is not None:
            clauses.append({"topic": {"$eq": topic}})
        if year_from is not None:
            clauses.append({"year": {"$gte": year_from}})
        self.where: dict[str, Any] | None = (
            None if not clauses else clauses[0] if len(clauses) == 1 else {"$and": clauses}
        )

    def _keep(self, m: ChunkMeta) -> bool:
        if self.topic is not None and m.topic != self.topic:
            return False
        return self.year_from is None or (m.year is not None and m.year >= self.year_from)

    def dense_search(
        self,
        query: str,
        k: int,
        include_quarantined: bool = False,
        where: dict[str, Any] | None = None,
        query_is_passage: bool = False,
    ) -> list[ScoredChunk]:
        return self.base.dense_search(
            query, k, include_quarantined, _and(where, self.where), query_is_passage
        )

    def bm25_search(
        self,
        query: str,
        k: int,
        include_quarantined: bool = False,
        predicate: Callable[[ChunkMeta], bool] | None = None,
    ) -> list[ScoredChunk]:
        def combined(m: ChunkMeta) -> bool:
            return self._keep(m) and (predicate is None or predicate(m))

        return self.base.bm25_search(query, k, include_quarantined, combined)

    def metadata(self) -> list[ChunkMeta]:
        return [m for m in self.base.metadata() if self._keep(m)]


# --------------------------------------------------------------------------- client


def _error(req: SearchRequest, kind: Any, message: str) -> SearchResponse:
    err = ToolError(
        source=Source.LOCAL_KB, kind=kind, retryable=False, message=message, query=req.query
    )
    return SearchResponse(source=Source.LOCAL_KB, request=req, error=err)


def chunk_to_passage(hit: ScoredChunk, paper_id: str) -> Passage | None:
    """Map one retrieved chunk to a Passage of `paper_id`, the single local-KB mapping.

    Text is sanitised, stripped and cut to MAX_PASSAGE_CHARS; None when nothing is left.
    The id is `<paper_id>#<chunk id without the raw arxiv_id prefix>`.
    """
    c = hit.chunk
    text = sanitize_source_text(c.text).strip()
    if not text:
        return None
    if len(text) > MAX_PASSAGE_CHARS:
        logger.info("local_kb: chunk %s cut to %d chars", c.id, MAX_PASSAGE_CHARS)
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


class LocalKBClient:
    """Hybrid search over the local Chroma + BM25 index. Honours `req.topic` only if the
    topic filter is enabled, with fallback to unfiltered search when results < k.

    Create ONE instance and share it across workers (tools.sources.factory does): models
    and index are loaded in the constructor, and search() holds a per-instance lock.

    Paper ids: arXiv-format ids -> ``arxiv:<id>`` (versionless), anything else ->
    ``local:<slug>``; a paper whose id yields no valid slug is dropped (one warning per
    paper). Passage ids: ``<paper_id>#<section_idx>:<chunk_idx>``.
    """

    name: ClassVar[Source] = Source.LOCAL_KB

    def __init__(self, deps: LocalKBDeps) -> None:
        self.deps = deps
        cfg = deps.settings.sources.local_kb
        self.strategy = check_llm_free(get_strategy(cfg.strategy, deps.settings))
        self.topic_filter = cfg.topic_filter
        self._warned: set[str] = set()
        # One instance is shared by all literature workers. Concurrent retrieve() calls on
        # the real index failed (e2e run, 2 of 3 workers), and parallel embedding on the
        # CPU gives no speedup: searches are serialised.
        self._lock = threading.Lock()
        with self._lock:
            self._warm_up()

    def _warm_up(self) -> None:
        """Load the embedding model, BM25 store and reranker now, not on the first search
        (lazy loading under concurrent first searches is not thread-safe). Uses public
        hooks only; a failure is logged and reported again by search() as a ToolError."""
        retrieval = self.deps.retrieval
        if retrieval is None:
            return
        try:
            embedder = getattr(retrieval.index, "embedder", None)
            if embedder is not None:
                embedder.embed_query("warm up")
            retrieval.index.bm25_search("warm up", 1)
            warm = getattr(retrieval.reranker, "warm_up", None)
            if self.strategy.rerank and callable(warm):
                warm()
        except Exception:
            logger.exception("local_kb: warm-up failed; searches will report the error")

    # -- retrieval ---------------------------------------------------------------------

    def _deps_for(self, index: SearchIndex) -> RetrievalDeps:
        """RetrievalDeps without an LLM, whatever the injected deps carry."""
        base = self.deps.retrieval
        assert base is not None
        return RetrievalDeps(
            index=index,
            llm=None,
            reranker=base.reranker,
            rrf_k=base.rrf_k,
            max_question_chars=base.max_question_chars,
        )

    def _retrieve(self, req: SearchRequest, topic: str | None) -> list[ScoredChunk]:
        assert self.deps.retrieval is not None
        index: SearchIndex = self.deps.retrieval.index
        if topic is not None or req.year_from is not None:
            index = _FilteredIndex(index, topic, req.year_from)
        strategy = with_top_k(self.strategy, req.max_results)
        return retrieve(req.query, strategy, deps=self._deps_for(index)).chunks

    def _search_chunks(self, req: SearchRequest) -> tuple[list[ScoredChunk], FilterMode]:
        if not (self.topic_filter and req.topic is not None):
            return self._retrieve(req, None), "off"
        hits = self._retrieve(req, req.topic)
        if len(hits) >= req.max_results:
            return hits, "filtered"
        return self._retrieve(req, None), "fallback_unfiltered"

    # -- mapping -----------------------------------------------------------------------

    def _paper_id(self, raw: str) -> str | None:
        pid = arxiv_paper_id(raw) or local_paper_id(raw)
        if pid is None and raw not in self._warned:  # runs under self._lock (search)
            self._warned.add(raw)
            logger.warning("local_kb: paper %r has no usable id; dropped", raw)
        return pid

    def _to_response(self, req: SearchRequest, hits: list[ScoredChunk]) -> SearchResponse:
        papers: dict[str, PaperRef] = {}
        passages: list[Passage] = []
        for hit in hits:
            c = hit.chunk
            pid = self._paper_id(c.arxiv_id)
            if pid is None:
                continue
            passage = chunk_to_passage(hit, pid)
            if passage is None:
                continue
            if pid not in papers:
                papers[pid] = PaperRef(
                    paper_id=pid,
                    title=c.title or pid,
                    authors=c.authors,
                    year=c.year if c.year is None or 1990 <= c.year <= 2100 else None,
                    url=f"https://arxiv.org/abs/{pid.removeprefix('arxiv:')}"
                    if pid.startswith("arxiv:")
                    else None,
                    found_via=[Source.LOCAL_KB],
                    in_local_kb=True,
                )
            passages.append(passage)
        return SearchResponse(
            source=Source.LOCAL_KB, request=req, papers=list(papers.values()), passages=passages
        )

    # -- SourceClient ------------------------------------------------------------------

    def search(self, req: SearchRequest) -> SearchResponse:
        """Never raises: retrieval or index failures come back as ``SearchResponse.error``
        (traceback logged server-side, message generic). Serialised per instance."""
        with self._lock:
            return self._search(req)

    def _search(self, req: SearchRequest) -> SearchResponse:
        try:
            if self.deps.retrieval is None:
                return _error(req, "not_found", "local knowledge base is not available")
            hits, mode = self._search_chunks(req)
            logger.info(
                "local_kb search: %d chunks, topic=%s, filter mode=%s", len(hits), req.topic, mode
            )
            return self._to_response(req, hits)
        except RetrievalError as exc:
            return _error(req, "parse", str(exc)[:500])
        except ChunkIndexError:
            logger.exception("local_kb: index unavailable")
            return _error(req, "not_found", "local knowledge base index is unavailable")
        except Exception:
            logger.exception("local_kb: search failed")
            return _error(req, "http", "local knowledge base search failed")


__all__ = [
    "LocalKBClient",
    "LocalKBConfigError",
    "LocalKBDeps",
    "check_llm_free",
    "chunk_to_passage",
]
