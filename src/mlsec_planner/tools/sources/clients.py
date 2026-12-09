"""Source clients. Each external call goes through HttpFetcher (tools.sources._http):
timeout, tenacity retries (exponential backoff with full jitter), the shared RateLimiter,
the ResponseCache, and a typed ToolError instead of an exception.
"""

from __future__ import annotations

from typing import ClassVar

from mlsec_planner.contracts import SearchRequest, SearchResponse, Source
from mlsec_planner.tools.sources._common import HttpSourceDeps
from mlsec_planner.tools.sources.arxiv import ArxivClient
from mlsec_planner.tools.sources.local_kb import LocalKBClient, LocalKBDeps
from mlsec_planner.tools.sources.s2 import SemanticScholarClient

__all__ = [
    "ArxivClient",
    "HttpSourceDeps",
    "LocalKBClient",
    "LocalKBDeps",
    "OpenAlexClient",
    "SemanticScholarClient",
]


class OpenAlexClient:
    """OpenAlex works search (same wrapper pattern; access terms not yet verified)."""

    name: ClassVar[Source] = Source.OPENALEX

    def __init__(self, deps: HttpSourceDeps) -> None:
        self.deps = deps

    def search(self, req: SearchRequest) -> SearchResponse:
        raise NotImplementedError
