"""LocalKBClient against the real index (Chroma + BM25 + local embedding model).

Integration test, deselected by default. Run it with:

    uv run pytest -m integration tests/sources/test_local_kb_integration.py

Needs the built index under paths.index_dir and the embedding model (downloaded on first use).
Read-only: the index is opened with autosave=False. No LLM is constructed (patched to fail).
Also runs 3 concurrent searches on one client (regression of the first e2e run).
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

import pytest

from mlsec_planner.contracts import SearchRequest, SearchResponse
from mlsec_planner.retrieval.strategies import RetrievalDeps

EXPECTED = "arxiv:2508.21146"
QUERY = "likelihood ratio membership inference synthetic data"


@pytest.mark.integration
def test_real_index_hybrid_search(monkeypatch: pytest.MonkeyPatch) -> None:
    import mlsec_planner.llm as llm
    import mlsec_planner.retrieval.strategies as strategies
    from mlsec_planner.config import get_settings
    from mlsec_planner.ingest.index import ChunkIndex
    from mlsec_planner.tools.sources.local_kb import LocalKBClient, LocalKBDeps

    def no_llm(*args: object, **kwargs: object) -> None:
        raise AssertionError("local_kb must not construct an LLM")

    for name in ("get_structured_llm", "get_chat_model"):
        monkeypatch.setattr(llm, name, no_llm)
    monkeypatch.setattr(strategies, "get_structured_llm", no_llm)

    settings = get_settings()
    assert settings.sources.local_kb.strategy == "hybrid"
    index = ChunkIndex.from_config(
        settings.paths.resolve().index_dir, settings.retrieval, autosave=False
    )
    client = LocalKBClient(LocalKBDeps(settings=settings, retrieval=RetrievalDeps(index=index)))

    resp = client.search(SearchRequest(query=QUERY, max_results=10))
    _check(resp)

    # Regression (first e2e run): 3 workers share one client and search concurrently.
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [
            pool.submit(client.search, SearchRequest(query=QUERY, max_results=10)) for _ in range(3)
        ]
        for fut in futures:
            _check(fut.result(timeout=600))


def _check(resp: SearchResponse) -> None:
    assert resp.error is None, resp.error
    ids = [p.paper_id for p in resp.papers]
    assert EXPECTED in ids, ids
    assert all(re.fullmatch(r"arxiv:\d{4}\.\d{4,5}", i) for i in ids), ids
    assert all(p.paper_id in ids for p in resp.passages)
