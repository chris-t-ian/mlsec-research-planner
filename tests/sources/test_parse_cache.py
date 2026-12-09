"""A response body is cached only after it parsed (no cache poisoning by a 200 garbage body)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest
from http_fakes import json_response
from pydantic import SecretStr
from test_arxiv_source import entry, feed
from test_openalex import page as oa_page
from test_openalex import work
from test_s2 import item, page

from mlsec_planner.contracts import SearchRequest, Source
from mlsec_planner.tools.sources._common import HttpSourceClient
from mlsec_planner.tools.sources.arxiv import ArxivClient
from mlsec_planner.tools.sources.factory import http_deps
from mlsec_planner.tools.sources.openalex import OpenAlexClient
from mlsec_planner.tools.sources.s2 import SemanticScholarClient

HTML = "<html><body>Service temporarily unavailable</body></html>"
REQ = SearchRequest(query="membership inference synthetic data")

# (source, client class, valid body, garbage body)
CASES = [
    pytest.param(Source.ARXIV, ArxivClient, feed(entry()), HTML, id="arxiv"),
    pytest.param(
        Source.SEMANTIC_SCHOLAR,
        SemanticScholarClient,
        json_response(page(item())).text,
        HTML,
        id="s2",
    ),
    pytest.param(
        Source.OPENALEX, OpenAlexClient, json_response(oa_page(work())).text, HTML, id="openalex"
    ),
]


def _build(
    make_infra: Callable[..., Any], source: Source, cls: type[HttpSourceClient], bodies: list[str]
) -> tuple[HttpSourceClient, Any]:
    queue = list(bodies)

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=queue.pop(0))

    infra, rec = make_infra(respond, openalex_api_key=SecretStr("oa-test-key"))
    return cls(http_deps(infra, source)), rec


@pytest.mark.parametrize(("source", "cls", "good", "bad"), CASES)
def test_garbage_body_is_not_cached_and_next_good_body_is(
    make_infra: Any, source: Source, cls: Any, good: str, bad: str
) -> None:
    c, rec = _build(make_infra, source, cls, [bad, good])
    first = c.search(REQ)
    assert first.error is not None and first.error.kind == "parse"
    assert len(c.fetcher.cache) == 0

    second = c.search(REQ)  # not served from a poisoned cache: goes to the network again
    assert second.error is None and second.papers and not second.from_cache
    assert len(rec.requests) == 2
    assert len(c.fetcher.cache) == 1

    third = c.search(REQ)
    assert third.error is None and third.from_cache
    assert len(rec.requests) == 2


@pytest.mark.parametrize(("source", "cls", "good", "bad"), CASES)
def test_demo_mode_after_parse_failure_is_a_cache_miss(
    make_infra: Any, source: Source, cls: Any, good: str, bad: str
) -> None:
    c, rec = _build(make_infra, source, cls, [bad])
    assert c.search(REQ).error is not None
    c.fetcher.demo_mode = True
    resp = c.search(REQ)
    assert resp.error is not None
    assert resp.error.kind == "not_found"
    assert len(rec.requests) == 1
