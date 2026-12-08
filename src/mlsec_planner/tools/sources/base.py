"""The protocol every literature source implements."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from mlsec_planner.contracts import SearchRequest, SearchResponse, Source


@runtime_checkable
class SourceClient(Protocol):
    """A literature source. `search` must never raise for network, HTTP, rate-limit or parse
    errors: it returns a SearchResponse with `error` set to a ToolError instead.
    """

    name: Source

    def search(self, req: SearchRequest) -> SearchResponse: ...
