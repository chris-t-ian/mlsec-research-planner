"""Search tools of the literature worker: one function tool per injected source.

Every tool takes `contracts.SearchRequest` as its argument schema. Results reach the LLM
as a small JSON status line (machine-readable keys only, no prose) followed by the
retrieved text in spotlighted blocks. Error messages from sources are never shown to the
LLM (they may contain response text): only the error kind.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from pydantic import ValidationError

from mlsec_planner.agent.planner.spotlight import new_boundary, untrusted_block
from mlsec_planner.contracts import SearchRequest, SearchResponse
from mlsec_planner.tools.sources.base import SourceClient


def tool_name(source: SourceClient) -> str:
    return f"search_{source.name.value}"


def worker_tools(sources: Sequence[SourceClient]) -> list[dict[str, Any]]:
    """OpenAI function specs, one per source, all with SearchRequest as parameters. Pass
    the same list to llm_client.tool_client so the budget guard counts what is sent."""
    schema = SearchRequest.model_json_schema()
    return [
        {
            "type": "function",
            "function": {
                "name": tool_name(s),
                "description": f"Search {s.name.value} for prior work.",
                "parameters": schema,
            },
        }
        for s in sources
    ]


def parse_request(args: Any, *, max_results_cap: int) -> SearchRequest | list[str]:
    """SearchRequest from the LLM's arguments, or the validation problems (field paths and
    messages, never the submitted values).

    Code-side overrides: max_results is capped at planner.lit_top_k; topic is always
    dropped (no topic filter in retrieval until Chris decides, decision log D10).
    """
    try:
        req = SearchRequest.model_validate(args)
    except ValidationError as exc:
        return [
            f"{'.'.join(str(x) for x in e['loc']) or 'arguments'}: {e['msg']}" for e in exc.errors()
        ]
    return req.model_copy(
        update={"max_results": min(req.max_results, max_results_cap), "topic": None}
    )


def status_line(**fields: Any) -> str:
    return json.dumps(fields, sort_keys=True, default=str)


def render_response(resp: SearchResponse) -> str:
    """Tool message for a search: status line, then one spotlighted block per passage
    (and per paper without passages)."""
    if resp.error is not None:
        return status_line(
            source=resp.source.value,
            status="error",
            kind=resp.error.kind,
            retryable=resp.error.retryable,
        )
    boundary = new_boundary()
    titles = {p.paper_id: p for p in resp.papers}
    blocks = [
        untrusted_block(
            boundary,
            {
                "passage_id": p.passage_id,
                "paper_id": p.paper_id,
                "title": titles[p.paper_id].title if p.paper_id in titles else None,
                "year": titles[p.paper_id].year if p.paper_id in titles else None,
                "section": p.section,
            },
            p.text,
        )
        for p in resp.passages
    ]
    with_text = {p.paper_id for p in resp.passages}
    blocks += [
        untrusted_block(
            boundary, {"paper_id": p.paper_id, "year": p.year, "kind": "title"}, p.title
        )
        for p in resp.papers
        if p.paper_id not in with_text
    ]
    head = status_line(
        source=resp.source.value,
        status="ok",
        papers=len(resp.papers),
        passages=len(resp.passages),
    )
    return "\n".join([head, *blocks])
