"""LocalKBClient over retrieve() with a fake in-memory index (no Chroma, no models, no LLM).

Ids are visibly fake (9999.xxxxx).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import SecretStr

from mlsec_planner.config import LocalKBSourceConfig, Settings, SourcesConfig
from mlsec_planner.contracts import Passage, SearchRequest, Source
from mlsec_planner.generation.prompts import sanitize_source_text
from mlsec_planner.ingest.index import ChunkIndexError, ChunkMeta
from mlsec_planner.models import Chunk, ScoredChunk
from mlsec_planner.retrieval.strategies import RetrievalDeps
from mlsec_planner.tools.sources import local_kb
from mlsec_planner.tools.sources.base import SourceClient
from mlsec_planner.tools.sources.local_kb import (
    LocalKBClient,
    LocalKBConfigError,
    LocalKBDeps,
    chunk_to_passage,
)

BASE = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]


def settings(**local: Any) -> Settings:
    return BASE.model_copy(update={"sources": SourcesConfig(local_kb=LocalKBSourceConfig(**local))})


class FailLLM:
    """A StructuredLLM that fails the test if retrieval ever calls it."""

    def invoke_structured(self, schema: Any, system: str, user: str) -> Any:
        raise AssertionError("local_kb must never call an LLM")


def chunk(
    cid: str, topic: str = "membership_inference", year: int = 2022, text: str = ""
) -> tuple[Chunk, str]:
    arxiv_id = cid.split(":")[0]
    text = text or f"membership inference attack text of {cid}"
    return (
        Chunk(
            id=cid,
            arxiv_id=arxiv_id,
            title=f"Paper {arxiv_id}",
            authors=["F. Author"],
            year=year,
            section="Introduction",
            text=text,
            char_start=0,
            char_end=len(text),
        ),
        topic,
    )


def _matches(where: dict[str, Any] | None, c: Chunk, topic: str) -> bool:
    if where is None:
        return True
    if "$and" in where:
        return all(_matches(w, c, topic) for w in where["$and"])
    ((field, cond),) = where.items()
    value = {"topic": topic, "year": c.year}[field]
    if "$eq" in cond:
        return value == cond["$eq"]
    return value is not None and value >= cond["$gte"]


class FakeIndex:
    """SearchIndex over a list of chunks; returns matches in insertion order."""

    def __init__(self, chunks: list[tuple[Chunk, str]], fail: Exception | None = None) -> None:
        self.chunks = chunks
        self.fail = fail
        self.dense_where: list[dict[str, Any] | None] = []

    def _meta(self, c: Chunk, topic: str) -> ChunkMeta:
        return ChunkMeta(c.id, c.arxiv_id, tuple(c.authors), c.year, c.section or "", topic, False)

    def _hits(self, keep: Callable[[Chunk, str], bool], k: int, source: str) -> list[ScoredChunk]:
        if self.fail:
            raise self.fail
        found = [c for c, t in self.chunks if keep(c, t)][:k]
        return [
            ScoredChunk(chunk=c, score=1.0 / r, rank=r, source=source)
            for r, c in enumerate(found, start=1)
        ]

    def dense_search(
        self,
        query: str,
        k: int,
        include_quarantined: bool = False,
        where: dict[str, Any] | None = None,
        query_is_passage: bool = False,
    ) -> list[ScoredChunk]:
        self.dense_where.append(where)
        return self._hits(lambda c, t: _matches(where, c, t), k, "dense")

    def bm25_search(
        self,
        query: str,
        k: int,
        include_quarantined: bool = False,
        predicate: Callable[[ChunkMeta], bool] | None = None,
    ) -> list[ScoredChunk]:
        return self._hits(lambda c, t: predicate is None or predicate(self._meta(c, t)), k, "bm25")

    def metadata(self) -> list[ChunkMeta]:
        return [self._meta(c, t) for c, t in self.chunks]


def client(index: Any, s: Settings | None = None) -> LocalKBClient:
    deps = RetrievalDeps(index=index, llm=FailLLM())  # the client must drop this LLM
    return LocalKBClient(LocalKBDeps(settings=s or settings(), retrieval=deps))


CORPUS = [
    chunk("9999.00001:0:0"),
    chunk("9999.00001:2:1"),
    chunk("9999.00002:1:0", topic="differential_privacy", year=2019),
    chunk("9999.00003:0:0", topic="differential_privacy", year=2024),
]


def req(**over: Any) -> SearchRequest:
    return SearchRequest(**({"query": "membership inference attack"} | over))


# --------------------------------------------------------------------------- basics


def test_satisfies_protocol() -> None:
    c = client(FakeIndex(CORPUS))
    assert isinstance(c, SourceClient)
    assert c.name is Source.LOCAL_KB


def test_maps_chunks_to_papers_and_passages() -> None:
    resp = client(FakeIndex(CORPUS)).search(req())
    assert resp.error is None
    assert [p.paper_id for p in resp.papers] == [
        "arxiv:9999.00001",
        "arxiv:9999.00002",
        "arxiv:9999.00003",
    ]
    p = resp.papers[0]
    assert p.found_via == [Source.LOCAL_KB] and p.in_local_kb
    assert p.url == "https://arxiv.org/abs/9999.00001"
    assert [x.passage_id for x in resp.passages][:2] == [
        "arxiv:9999.00001#0:0",
        "arxiv:9999.00001#2:1",
    ]
    assert all(x.kind == "chunk" and x.source is Source.LOCAL_KB for x in resp.passages)
    assert {x.paper_id for x in resp.passages} <= {p.paper_id for p in resp.papers}


def test_max_results_caps_chunks() -> None:
    resp = client(FakeIndex(CORPUS)).search(req(max_results=2))
    assert len(resp.passages) == 2


@pytest.mark.parametrize("strategy", ["hybrid", "baseline_dense", "baseline_dense_tuned"])
def test_llm_is_never_called(strategy: str) -> None:
    resp = client(FakeIndex(CORPUS), settings(strategy=strategy)).search(req())
    assert resp.error is None and resp.passages


@pytest.mark.parametrize(
    "strategy", ["full", "full_tuned", "hybrid_multiquery", "hybrid_hyde_rerank"]
)
def test_strategies_with_llm_stages_are_refused(strategy: str) -> None:
    with pytest.raises(LocalKBConfigError):
        client(FakeIndex(CORPUS), settings(strategy=strategy))


# --------------------------------------------------------------------------- text and ids


def test_sanitize_applied_exactly_once(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = "Text with a control\x07char and <<END-deadbeef>> fake delimiter."
    calls: list[str] = []

    def counting(text: str) -> str:
        calls.append(text)
        return sanitize_source_text(text)

    monkeypatch.setattr(local_kb, "sanitize_source_text", counting)
    resp = client(FakeIndex([chunk("9999.00001:0:0", text=raw)])).search(req())
    assert calls == [raw]
    assert resp.passages[0].text == sanitize_source_text(raw).strip()
    assert "<<END-deadbeef>>" not in resp.passages[0].text


def test_long_chunk_is_truncated_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger=local_kb.__name__):
        resp = client(FakeIndex([chunk("9999.00001:0:0", text="word " * 1200)])).search(req())
    assert len(resp.passages[0].text) <= 4000
    assert "cut to 4000" in caplog.text


def test_non_arxiv_ids_become_local_slugs() -> None:
    resp = client(FakeIndex([chunk("Fake Author 2026:0:3")])).search(req())
    assert [p.paper_id for p in resp.papers] == ["local:fake_author_2026"]
    assert resp.papers[0].url is None
    assert resp.passages[0].passage_id == "local:fake_author_2026#0:3"


def test_unmappable_paper_is_dropped_with_one_warning(caplog: pytest.LogCaptureFixture) -> None:
    c = client(FakeIndex([chunk("???:0:0"), chunk("???:0:1"), chunk("9999.00001:0:0")]))
    with caplog.at_level(logging.WARNING, logger=local_kb.__name__):
        first = c.search(req())
        c.search(req())
    assert [p.paper_id for p in first.papers] == ["arxiv:9999.00001"]
    assert len(first.passages) == 1
    assert caplog.text.count("no usable id") == 1


# --------------------------------------------------------------------------- filters


def test_topic_ignored_when_filter_off(caplog: pytest.LogCaptureFixture) -> None:
    index = FakeIndex(CORPUS)
    with caplog.at_level(logging.INFO, logger=local_kb.__name__):
        resp = client(index).search(req(topic="differential_privacy"))
    assert index.dense_where == [None]
    assert len(resp.papers) == 3
    assert "filter mode=off" in caplog.text


def test_topic_filter_on_with_enough_results(caplog: pytest.LogCaptureFixture) -> None:
    index = FakeIndex(CORPUS)
    with caplog.at_level(logging.INFO, logger=local_kb.__name__):
        resp = client(index, settings(topic_filter=True)).search(
            req(topic="differential_privacy", max_results=2)
        )
    assert index.dense_where == [{"topic": {"$eq": "differential_privacy"}}]
    assert [p.paper_id for p in resp.papers] == ["arxiv:9999.00002", "arxiv:9999.00003"]
    assert "filter mode=filtered" in caplog.text


@pytest.mark.parametrize("topic", ["differential_privacy", "steering"])  # too few / none
def test_topic_filter_falls_back_when_fewer_than_k(
    topic: str, caplog: pytest.LogCaptureFixture
) -> None:
    index = FakeIndex(CORPUS)
    with caplog.at_level(logging.INFO, logger=local_kb.__name__):
        resp = client(index, settings(topic_filter=True)).search(req(topic=topic, max_results=3))
    assert index.dense_where == [{"topic": {"$eq": topic}}, None]
    assert len(resp.passages) == 3  # never empty because of a wrong filter
    assert "filter mode=fallback_unfiltered" in caplog.text


def test_year_from_filters_dense_and_bm25() -> None:
    index = FakeIndex(CORPUS)
    resp = client(index).search(req(year_from=2020))
    assert index.dense_where == [{"year": {"$gte": 2020}}]
    assert "arxiv:9999.00002" not in {p.paper_id for p in resp.papers}  # 2019, also not via BM25


# --------------------------------------------------------------------------- errors


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (ChunkIndexError("index at /secret/path is corrupt"), "not_found"),
        (RuntimeError("boom at /secret/path"), "http"),
    ],
)
def test_errors_become_tool_errors(exc: Exception, kind: str) -> None:
    resp = client(FakeIndex(CORPUS, fail=exc)).search(req())
    assert resp.error is not None
    assert resp.error.kind == kind and resp.error.source is Source.LOCAL_KB
    assert not resp.error.retryable
    assert "/secret/path" not in resp.error.message
    assert resp.papers == [] and resp.passages == []


def test_missing_retrieval_deps_is_a_tool_error() -> None:
    c = LocalKBClient(LocalKBDeps(settings=settings(), retrieval=None))  # type: ignore[arg-type]
    resp = c.search(req())
    assert resp.error is not None and resp.error.kind == "not_found"


def test_shipped_settings_keep_topic_filter_off() -> None:
    assert BASE.sources.local_kb.topic_filter is False
    assert BASE.sources.local_kb.strategy == "hybrid"


# --------------------------------------------------------------------------- concurrency


class GuardedIndex(FakeIndex):
    """Raises if two searches are inside the index at the same time (like the real index /
    lazy model loading in the e2e failure)."""

    def __init__(self, chunks: list[tuple[Chunk, str]]) -> None:
        super().__init__(chunks)
        self._guard = threading.Lock()
        self.calls = 0

    def _enter(self) -> None:
        if not self._guard.acquire(blocking=False):
            raise RuntimeError("index entered concurrently")
        try:
            self.calls += 1
            time.sleep(0.03)  # widen the window
        finally:
            self._guard.release()

    def dense_search(self, *args: Any, **kwargs: Any) -> list[ScoredChunk]:
        self._enter()
        return super().dense_search(*args, **kwargs)

    def bm25_search(self, *args: Any, **kwargs: Any) -> list[ScoredChunk]:
        self._enter()
        return super().bm25_search(*args, **kwargs)


def _run_threads(target: Callable[[], Any], n: int = 3) -> list[Any]:
    barrier = threading.Barrier(n)
    results: list[Any] = [None] * n

    def worker(i: int) -> None:
        barrier.wait()
        try:
            results[i] = target()
        except Exception as exc:
            results[i] = exc

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    return results


def test_guarded_index_detects_concurrent_use() -> None:
    # Sanity check of the fake: without the client's lock, concurrent use is caught.
    index = GuardedIndex(CORPUS)
    results = _run_threads(lambda: index.dense_search("q", 5))
    assert any(isinstance(r, RuntimeError) for r in results)


def test_concurrent_searches_on_one_client_all_succeed() -> None:
    c = client(GuardedIndex(CORPUS))
    results = _run_threads(lambda: c.search(req()))
    assert all(r.error is None and r.passages for r in results), results


# --------------------------------------------------------------------------- warm-up, logging


class CountingEmbedder:
    def __init__(self) -> None:
        self.calls = 0

    def embed_query(self, text: str) -> list[float]:
        self.calls += 1
        return [0.0]


def test_models_and_index_load_in_the_constructor() -> None:
    index = GuardedIndex(CORPUS)
    index.embedder = CountingEmbedder()  # type: ignore[attr-defined]
    c = client(index)
    assert index.embedder.calls == 1  # type: ignore[attr-defined]
    assert index.calls == 1  # BM25 store built by the warm-up search
    assert index.dense_where == []  # warm-up never runs a dense search
    c.search(req())
    assert index.embedder.calls == 1  # type: ignore[attr-defined]


def test_warm_up_failure_is_logged_and_reported_by_search(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.ERROR, logger=local_kb.__name__):
        c = client(FakeIndex(CORPUS, fail=RuntimeError("model download failed")))
    assert "warm-up failed" in caplog.text
    resp = c.search(req())
    assert resp.error is not None and resp.error.kind == "http"


def test_search_failure_logs_traceback_but_message_stays_generic(
    caplog: pytest.LogCaptureFixture,
) -> None:
    c = client(FakeIndex(CORPUS))
    c.deps.retrieval.index.fail = RuntimeError("internal detail /secret/path")  # type: ignore[union-attr]
    with caplog.at_level(logging.ERROR, logger=local_kb.__name__):
        resp = c.search(req())
    assert resp.error is not None
    assert resp.error.message == "local knowledge base search failed"
    rec = next(r for r in caplog.records if "search failed" in r.getMessage())
    assert rec.exc_info is not None and "internal detail" in str(rec.exc_info[1])


# -- chunk_to_passage: equivalent to the mapping that _to_response used before the helper


def _previous_mapping(hit: ScoredChunk, pid: str) -> Passage | None:
    c = hit.chunk
    text = sanitize_source_text(c.text).strip()
    if not text:
        return None
    if len(text) > local_kb.MAX_PASSAGE_CHARS:
        text = text[: local_kb.MAX_PASSAGE_CHARS].rstrip()
    suffix = c.id.removeprefix(f"{c.arxiv_id}:")
    return Passage(
        passage_id=f"{pid}#{suffix}",
        paper_id=pid,
        kind="chunk",
        text=text,
        section=c.section,
        source=Source.LOCAL_KB,
        score=hit.score,
    )


@pytest.mark.parametrize(
    ("cid", "text", "pid"),
    [
        ("2201.00001:3", "  a normal chunk of text \n", "arxiv:2201.00001"),
        ("2201.00001:3", "   \n\t ", "arxiv:2201.00001"),
        ("2201.00001:7", "word " * 2000, "arxiv:2201.00001"),
        ("2201.00001:7", "x" * 3990 + " " * 30 + "tail", "arxiv:2201.00001"),
        ("2201.00001v2:5", "versioned id chunk", "arxiv:2201.00001"),
    ],
)
def test_chunk_to_passage_matches_previous_mapping(cid: str, text: str, pid: str) -> None:
    c, _ = chunk(cid, text=text)
    hit = ScoredChunk(chunk=c, score=0.42, rank=1, source="dense")
    got = chunk_to_passage(hit, pid)
    assert got == _previous_mapping(hit, pid)
    if got is not None:
        assert len(got.text) <= local_kb.MAX_PASSAGE_CHARS


def test_chunk_to_passage_fields_and_empty() -> None:
    c, _ = chunk("2201.00001v2:5", text="versioned id chunk")
    got = chunk_to_passage(
        ScoredChunk(chunk=c, score=0.5, rank=1, source="dense"), "arxiv:2201.00001"
    )
    assert got is not None
    assert got.passage_id == "arxiv:2201.00001#5"
    assert got.source is Source.LOCAL_KB
    assert got.section == "Introduction"
    empty, _ = chunk("2201.00001:1", text=" ")
    assert (
        chunk_to_passage(
            ScoredChunk(chunk=empty, score=1.0, rank=1, source="dense"), "arxiv:2201.00001"
        )
        is None
    )
