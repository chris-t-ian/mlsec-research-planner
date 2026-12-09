"""Source clients. Each external call goes through HttpFetcher (tools.sources._http):
timeout, tenacity retries (exponential backoff with full jitter), the shared RateLimiter,
the ResponseCache, and a typed ToolError instead of an exception.
"""

from __future__ import annotations

from mlsec_planner.tools.sources._common import HttpSourceDeps
from mlsec_planner.tools.sources.arxiv import ArxivClient
from mlsec_planner.tools.sources.local_kb import LocalKBClient, LocalKBDeps
from mlsec_planner.tools.sources.openalex import OpenAlexClient
from mlsec_planner.tools.sources.s2 import SemanticScholarClient

__all__ = [
    "ArxivClient",
    "HttpSourceDeps",
    "LocalKBClient",
    "LocalKBDeps",
    "OpenAlexClient",
    "SemanticScholarClient",
]
