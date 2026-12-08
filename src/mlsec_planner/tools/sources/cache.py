"""Persistent response cache for source clients (skeleton). Demo mode reads only from it."""

from __future__ import annotations

from pathlib import Path

from mlsec_planner.contracts import CONTRACTS_VERSION, SearchRequest, SearchResponse, Source


class ResponseCache:
    """On-disk cache of SearchResponses keyed by (contracts_version, source, request)."""

    def __init__(self, path: Path, contracts_version: str = CONTRACTS_VERSION) -> None:
        self.path = path
        self.contracts_version = contracts_version

    def get(self, source: Source, req: SearchRequest) -> SearchResponse | None:
        """The cached response (with from_cache=True), or None on a miss."""
        raise NotImplementedError

    def put(self, response: SearchResponse) -> None:
        """Store a successful response. Responses with `error` set are not cached."""
        raise NotImplementedError
