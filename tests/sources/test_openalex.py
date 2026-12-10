"""OpenAlexClient, offline. Ids are visibly fake (9999.xxxxx, 10.9999/..., W9999...).

Hand-built responses in the documented Work shape. SWITCH-TO-RECORDED: once
tests/fixtures/sources/openalex_search.json exists, test_recorded_fixture_parses checks the
real shape (in particular how arXiv appears in a work); hand-built tests stay for edge cases.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import httpx
import pytest
from http_fakes import json_response, recorded, recorded_params
from pydantic import SecretStr

from mlsec_planner.contracts import SearchRequest, Source
from mlsec_planner.tools.sources import openalex
from mlsec_planner.tools.sources.factory import http_deps
from mlsec_planner.tools.sources.openalex import (
    BUDGET_HEADERS,
    OpenAlexClient,
    parse_works,
    reconstruct_abstract,
)

KEY = "oa-test-key-123"


def work(**over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "https://openalex.org/W9999001",
        "doi": "https://doi.org/10.9999/Test-A",
        "ids": {
            "openalex": "https://openalex.org/W9999001",
            "doi": "https://doi.org/10.9999/Test-A",
        },
        "title": "A fake paper on membership inference",
        "display_name": "A fake paper on membership inference",
        "publication_year": 2024,
        "authorships": [
            {"author": {"display_name": "F. Author"}},
            {"author": {"display_name": "G. Author"}},
        ],
        "abstract_inverted_index": {
            "We": [0],
            "study": [1],
            "a": [2, 5],
            "fake": [3],
            "attack": [4],
        },
        "primary_location": {
            "landing_page_url": "https://fake.example/paper",
            "source": {"display_name": "Fake Venue"},
        },
        "locations": [],
    }
    return data | over


def page(*works: dict[str, Any]) -> dict[str, Any]:
    return {"meta": {"count": len(works)}, "results": list(works)}


def req(**over: Any) -> SearchRequest:
    return SearchRequest(**({"query": "membership inference synthetic data"} | over))


def client_for(make_infra: Any, respond: Any, key: str | None = KEY, **kw: Any) -> Any:
    infra, rec = make_infra(respond, openalex_api_key=SecretStr(key) if key else None, **kw)
    return OpenAlexClient(http_deps(infra, Source.OPENALEX)), rec


# --------------------------------------------------------------------------- key


def test_missing_key_still_searches_without_api_key_param(make_infra: Any) -> None:
    """Chris, 2026-12-10: key optional (replaces the old missing-key ToolError tests)."""
    c, rec = client_for(make_infra, lambda r: json_response(page(work())), key=None)
    resp = c.search(req())
    assert resp.error is None and len(resp.papers) == 1
    (r,) = rec.requests
    assert "api_key" not in r.url.params


def test_empty_key_counts_as_missing(make_infra: Any) -> None:
    infra, rec = make_infra(lambda r: json_response(page(work())), openalex_api_key=SecretStr(""))
    resp = OpenAlexClient(http_deps(infra, Source.OPENALEX)).search(req())
    assert resp.error is None
    assert "api_key" not in rec.requests[0].url.params


def test_missing_key_warns_once_per_client_not_per_request(
    make_infra: Any, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=openalex.__name__):
        c, _ = client_for(make_infra, lambda r: json_response(page(work())), key=None)
        c.search(req(query="one"))
        c.search(req(query="two"))
    warnings = [m for m in caplog.messages if "OPENALEX_API_KEY not set" in m]
    assert len(warnings) == 1


def test_key_set_logs_no_missing_key_warning(
    make_infra: Any, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=openalex.__name__):
        client_for(make_infra, lambda r: json_response(page()))
    assert "OPENALEX_API_KEY not set" not in caplog.text


def test_request_carries_key_and_params(make_infra: Any, tmp_path: Any) -> None:
    c, rec = client_for(make_infra, lambda r: json_response(page()))
    c.search(req(max_results=5, year_from=2021))
    (r,) = rec.requests
    assert str(r.url).startswith("https://api.openalex.org/works?")
    p = r.url.params
    assert (p["search"], p["per_page"], p["api_key"]) == (
        "membership inference synthetic data",
        "5",
        KEY,
    )
    assert p["filter"] == "from_publication_date:2021-01-01"
    cache_file = c.fetcher.cache.path
    assert KEY.encode() not in cache_file.read_bytes()


def test_key_never_in_errors(make_infra: Any) -> None:
    c, _ = client_for(make_infra, lambda r: httpx.Response(500))
    resp = c.search(req())
    assert resp.error is not None and KEY not in resp.error.message


# --------------------------------------------------------------------------- mapping


def test_abstract_reconstruction() -> None:
    assert reconstruct_abstract({"b": [1], "a": [0, 2]}) == "a b a"
    assert reconstruct_abstract(None) is None
    assert reconstruct_abstract({}) is None
    assert reconstruct_abstract({"a": "0"}) is None
    assert reconstruct_abstract({"a": [-1]}) is None


def test_maps_work(make_infra: Any) -> None:
    c, _ = client_for(make_infra, lambda r: json_response(page(work())))
    resp = c.search(req())
    assert resp.error is None
    (p,) = resp.papers
    assert p.paper_id == "doi:10.9999/test-a"
    assert p.alt_ids == ["openalex:W9999001"]
    assert (p.year, p.venue, p.authors) == (2024, "Fake Venue", ["F. Author", "G. Author"])
    assert p.url == "https://fake.example/paper"
    (x,) = resp.passages
    assert x.passage_id == "doi:10.9999/test-a#abstract"
    assert x.text == "A fake paper on membership inference\n\nWe study a fake attack a"


@pytest.mark.parametrize(
    "over",
    [
        {"doi": "https://doi.org/10.48550/arXiv.9999.00001"},
        {"ids": {"arxiv": "https://arxiv.org/abs/9999.00001v2"}},
        {"locations": [{"landing_page_url": "http://arxiv.org/abs/9999.00001v1"}]},
        {"locations": [{"pdf_url": "https://arxiv.org/pdf/9999.00001v3.pdf"}]},
        {"primary_location": {"landing_page_url": "https://arxiv.org/abs/9999.00001"}},
    ],
    ids=["datacite-doi", "ids-arxiv", "landing", "pdf", "primary"],
)
def test_arxiv_ids_found(over: dict[str, Any]) -> None:
    (rec,) = parse_works(json_response(page(work(**over))).text)
    assert rec.ids[0] == "arxiv:9999.00001"


def test_work_without_doi_or_arxiv_keeps_openalex_id() -> None:
    (rec,) = parse_works(json_response(page(work(doi=None, ids={}))).text)
    assert rec.ids == ["openalex:W9999001"]


def test_no_abstract_yields_paper_only(make_infra: Any) -> None:
    c, _ = client_for(make_infra, lambda r: json_response(page(work(abstract_inverted_index=None))))
    resp = c.search(req())
    assert len(resp.papers) == 1 and resp.passages == []


def test_title_falls_back_to_display_name() -> None:
    (rec,) = parse_works(json_response(page(work(title=None, display_name="Shown title"))).text)
    assert rec.title == "Shown title"


@pytest.mark.parametrize("body", ["nope", '{"results": 3}', "[]"])
def test_unexpected_body_is_a_parse_error(make_infra: Any, body: str) -> None:
    c, _ = client_for(make_infra, lambda r: httpx.Response(200, text=body))
    resp = c.search(req())
    assert resp.error is not None and resp.error.kind == "parse"


# --------------------------------------------------------------------------- headers, cache


def test_budget_headers_are_logged(make_infra: Any, caplog: pytest.LogCaptureFixture) -> None:
    headers = {
        "X-RateLimit-Cost-USD": "0.001",
        "X-RateLimit-Remaining-USD": "0.99",
        "X-RateLimit-Remaining": "9999",
    }
    c, _ = client_for(make_infra, lambda r: json_response(page(work()), **headers))
    with caplog.at_level(logging.INFO, logger=openalex.__name__):
        c.search(req())
    assert "X-RateLimit-Cost-USD=0.001" in caplog.text
    assert "X-RateLimit-Remaining-USD=0.99" in caplog.text
    assert "X-RateLimit-Remaining=9999" in caplog.text


def test_cache_hit_logs_nothing_and_sends_nothing(
    make_infra: Any, caplog: pytest.LogCaptureFixture
) -> None:
    c, rec = client_for(make_infra, lambda r: json_response(page(work())))
    c.search(req())
    with caplog.at_level(logging.INFO, logger=openalex.__name__):
        again = c.search(req())
    assert again.from_cache and len(rec.requests) == 1
    assert "openalex budget" not in caplog.text


def test_demo_mode_makes_no_request(make_infra: Any) -> None:
    c, rec = client_for(make_infra, lambda r: json_response(page(work())), demo_mode=True)
    resp = c.search(req())
    assert resp.error is not None and resp.error.message == "not cached in demo mode"
    assert rec.requests == []


# --------------------------------------------------------------------------- recorded


@pytest.mark.parametrize("path", recorded_params("openalex_search"))
def test_recorded_fixture_parses(make_infra: Any, path: Path | None) -> None:
    body = recorded(path)
    c, _ = client_for(make_infra, lambda r: httpx.Response(200, text=body))
    resp = c.search(req(max_results=25))
    assert resp.error is None and resp.papers
    ids = {p.paper_id for p in resp.papers}
    assert all(p.paper_id in ids for p in resp.passages)


# --------------------------------------------------------------------------- budget headers


def test_budget_headers_are_exactly_the_confirmed_six() -> None:
    assert BUDGET_HEADERS == (
        "X-RateLimit-Cost-USD",
        "X-RateLimit-Remaining-USD",
        "X-RateLimit-Limit-USD",
        "X-RateLimit-Credits-Used",
        "X-RateLimit-Remaining",
        "X-RateLimit-Reset",
    )


def test_429_logs_required_headers_and_never_the_key(
    make_infra: Any, caplog: pytest.LogCaptureFixture
) -> None:
    headers = {
        "X-RateLimit-Credits-Required": "10",
        "X-RateLimit-Cost-Required-USD": "0.01",
        "X-RateLimit-Remaining-USD": "0.00",
    }
    c, rec = client_for(make_infra, lambda r: httpx.Response(429, headers=headers))
    with caplog.at_level(logging.INFO):
        resp = c.search(req())
    assert resp.error is not None and resp.error.kind == "rate_limited"
    assert "X-RateLimit-Credits-Required=10" in caplog.text
    assert "X-RateLimit-Cost-Required-USD=0.01" in caplog.text
    assert "X-RateLimit-Remaining-USD=0.00" in caplog.text
    assert KEY not in caplog.text and KEY not in resp.error.message
    assert len(rec.requests) > 1  # retried, each 429 logged


def test_key_never_in_logs_or_cache_on_success(
    make_infra: Any, caplog: pytest.LogCaptureFixture
) -> None:
    c, _ = client_for(
        make_infra, lambda r: json_response(page(work()), **{"X-RateLimit-Cost-USD": "0.01"})
    )
    with caplog.at_level(logging.DEBUG):
        c.search(req())
    assert KEY not in caplog.text
    assert KEY.encode() not in c.fetcher.cache.path.read_bytes()
