"""Source clients. Each external call goes through HttpFetcher (tools.sources._http):
timeout, tenacity retries (exponential backoff with full jitter), the shared RateLimiter,
the ResponseCache, and a typed ToolError instead of an exception.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from mlsec_planner.config import Settings
from mlsec_planner.contracts import SearchRequest, SearchResponse, Source
from mlsec_planner.tools.sources._http import HttpFetcher
from mlsec_planner.tools.sources.local_kb import LocalKBClient, LocalKBDeps

__all__ = [
    "ArxivClient",
    "HttpSourceDeps",
    "LocalKBClient",
    "LocalKBDeps",
    "OpenAlexClient",
    "SemanticScholarClient",
]


@dataclass
class HttpSourceDeps:
    """What an HTTP source client needs. `fetcher` wraps the shared per-source RateLimiter,
    the ResponseCache and demo mode (built by tools.sources.factory). `api_key` is optional
    (SEMANTIC_SCHOLAR_API_KEY; OPENALEX_API_KEY is required by OpenAlex).
    """

    settings: Settings
    fetcher: HttpFetcher
    api_key: str | None = None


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
