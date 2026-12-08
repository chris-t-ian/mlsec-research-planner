"""Stream B skeletons: called with valid contract objects, must raise NotImplementedError
until implemented (strict xfail). No network: the httpx client is never used.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import contract_factories as f
import httpx
import pytest
from pydantic import SecretStr

from mlsec_planner.config import Settings
from mlsec_planner.contracts import Source
from mlsec_planner.tools.sources.base import SourceClient
from mlsec_planner.tools.sources.cache import ResponseCache
from mlsec_planner.tools.sources.clients import (
    ArxivClient,
    HttpSourceDeps,
    LocalKBClient,
    LocalKBDeps,
    OpenAlexClient,
    SemanticScholarClient,
)
from mlsec_planner.tools.sources.dedupe import dedupe
from mlsec_planner.tools.sources.rate_limit import RateLimiter

NOT_IMPLEMENTED = pytest.mark.xfail(strict=True, raises=NotImplementedError)
SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]


def _no_network(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"unit tests must not touch the network: {request.url}")


@pytest.fixture
def http_deps(tmp_path: Path) -> Iterator[HttpSourceDeps]:
    with httpx.Client(transport=httpx.MockTransport(_no_network)) as client:
        yield HttpSourceDeps(
            settings=SETTINGS,
            http=client,
            limiter=RateLimiter(min_interval_s=1.0, max_concurrent=3),
            cache=ResponseCache(tmp_path / "cache"),
        )


def _clients(deps: HttpSourceDeps) -> list[SourceClient]:
    local = LocalKBClient(LocalKBDeps(settings=SETTINGS, retrieval=None))  # type: ignore[arg-type]
    return [local, ArxivClient(deps), SemanticScholarClient(deps), OpenAlexClient(deps)]


def test_clients_satisfy_protocol(http_deps: HttpSourceDeps) -> None:
    clients = _clients(http_deps)
    assert all(isinstance(c, SourceClient) for c in clients)
    assert [c.name for c in clients] == list(Source)


@NOT_IMPLEMENTED
@pytest.mark.parametrize("index", range(4), ids=[s.value for s in Source])
def test_search_not_implemented(http_deps: HttpSourceDeps, index: int) -> None:
    _clients(http_deps)[index].search(f.search_request())


CALLS: dict[str, Callable[[Path], object]] = {
    "rate_limiter_acquire": lambda p: RateLimiter(3.0, 1).acquire(),
    "rate_limiter_release": lambda p: RateLimiter(3.0, 1).release(),
    "cache_get": lambda p: ResponseCache(p).get(Source.ARXIV, f.search_request()),
    "cache_put": lambda p: ResponseCache(p).put(f.search_response()),
    "dedupe": lambda p: dedupe([f.findings(), f.findings(sub_question_id="q2")]),
}


@NOT_IMPLEMENTED
@pytest.mark.parametrize("name", sorted(CALLS))
def test_skeleton_not_implemented(name: str, tmp_path: Path) -> None:
    CALLS[name](tmp_path / "cache")
