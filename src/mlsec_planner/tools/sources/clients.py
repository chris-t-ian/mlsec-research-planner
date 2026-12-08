"""Source clients (skeletons). Each external call goes through a wrapper with timeout,
tenacity retries (exponential backoff with jitter), the shared RateLimiter, the
ResponseCache, and a typed ToolError instead of an exception.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import httpx

from mlsec_planner.config import Settings
from mlsec_planner.contracts import SearchRequest, SearchResponse, Source
from mlsec_planner.tools.sources.cache import ResponseCache
from mlsec_planner.tools.sources.rate_limit import RateLimiter

if TYPE_CHECKING:
    from mlsec_planner.retrieval.strategies import RetrievalDeps


@dataclass
class LocalKBDeps:
    settings: Settings
    retrieval: RetrievalDeps


@dataclass
class HttpSourceDeps:
    """Shared by the HTTP sources. `api_key` is optional (S2_API_KEY for Semantic Scholar)."""

    settings: Settings
    http: httpx.Client
    limiter: RateLimiter
    cache: ResponseCache
    api_key: str | None = None
    demo_mode: bool = False  # serve from cache only, never touch the network


class LocalKBClient:
    """Hybrid search over the local Chroma + BM25 index. Honours `req.topic` only if the
    topic filter is enabled, with fallback to unfiltered search when results < k.
    """

    name: ClassVar[Source] = Source.LOCAL_KB

    def __init__(self, deps: LocalKBDeps) -> None:
        self.deps = deps

    def search(self, req: SearchRequest) -> SearchResponse:
        raise NotImplementedError


class ArxivClient:
    """arXiv API search, at most one request every 3 seconds. Returns abstracts as passages."""

    name: ClassVar[Source] = Source.ARXIV

    def __init__(self, deps: HttpSourceDeps) -> None:
        self.deps = deps

    def search(self, req: SearchRequest) -> SearchResponse:
        raise NotImplementedError


class SemanticScholarClient:
    """Semantic Scholar search on the unauthenticated shared pool (about 1 request/s, at most
    3 concurrent, backoff on 429). Uses deps.api_key if S2_API_KEY is set.
    """

    name: ClassVar[Source] = Source.SEMANTIC_SCHOLAR

    def __init__(self, deps: HttpSourceDeps) -> None:
        self.deps = deps

    def search(self, req: SearchRequest) -> SearchResponse:
        raise NotImplementedError


class OpenAlexClient:
    """OpenAlex works search (same wrapper pattern; access terms not yet verified)."""

    name: ClassVar[Source] = Source.OPENALEX

    def __init__(self, deps: HttpSourceDeps) -> None:
        self.deps = deps

    def search(self, req: SearchRequest) -> SearchResponse:
        raise NotImplementedError
