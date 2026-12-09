"""Source factory: one shared limiter per source, settings bounds, no network."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from mlsec_planner.config import (
    ArxivSourceConfig,
    OpenAlexSourceConfig,
    SemanticScholarSourceConfig,
    Settings,
)
from mlsec_planner.contracts import Source
from mlsec_planner.tools.sources.factory import (
    SourceInfra,
    build_infra,
    build_source_clients,
    http_deps,
)

BASE = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]


def _no_network(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"unit tests must not touch the network: {request.url}")


def settings(tmp_path: Path, **update: object) -> Settings:
    paths = BASE.paths.model_copy(update={"cache_dir": tmp_path / "cache"})
    return BASE.model_copy(update={"paths": paths, **update})


@pytest.fixture
def infra(tmp_path: Path) -> Iterator[SourceInfra]:
    i = build_infra(settings(tmp_path), transport=httpx.MockTransport(_no_network))
    yield i
    i.close()


def test_one_limiter_per_source_shared_by_all_clients(infra: SourceInfra) -> None:
    a = http_deps(infra, Source.SEMANTIC_SCHOLAR).fetcher
    b = http_deps(infra, Source.SEMANTIC_SCHOLAR).fetcher
    arxiv = http_deps(infra, Source.ARXIV).fetcher
    assert a.limiter is b.limiter
    assert a.limiter is not arxiv.limiter
    assert a.cache is arxiv.cache and a.http is arxiv.http


def test_limits_from_settings(infra: SourceInfra) -> None:
    arxiv = infra.limiters[Source.ARXIV]
    s2 = infra.limiters[Source.SEMANTIC_SCHOLAR]
    assert (arxiv.min_interval_s, arxiv.max_concurrent) == (3.0, 1)
    assert (s2.min_interval_s, s2.max_concurrent) == (1.0, 3)


def test_each_factory_call_builds_fresh_instances(tmp_path: Path) -> None:
    s = settings(tmp_path)
    one, two = build_infra(s), build_infra(s)
    try:
        assert one.limiters[Source.ARXIV] is not two.limiters[Source.ARXIV]
    finally:
        one.close()
        two.close()


def test_cache_lives_under_cache_dir(infra: SourceInfra, tmp_path: Path) -> None:
    assert infra.cache.path == tmp_path / "cache" / "sources.sqlite3"


def test_demo_mode_and_api_key_come_from_settings(tmp_path: Path) -> None:
    s = settings(tmp_path, semantic_scholar_api_key=SecretStr("s2-test-key"))
    s = s.model_copy(update={"sources": s.sources.model_copy(update={"demo_mode": True})})
    i = build_infra(s, transport=httpx.MockTransport(_no_network))
    try:
        deps = http_deps(i, Source.SEMANTIC_SCHOLAR)
        assert deps.api_key == "s2-test-key"
        assert deps.fetcher.demo_mode is True
        assert http_deps(i, Source.ARXIV).api_key is None
    finally:
        i.close()


def test_empty_api_key_counts_as_unset(tmp_path: Path) -> None:
    i = build_infra(settings(tmp_path, semantic_scholar_api_key=SecretStr("")))
    try:
        assert http_deps(i, Source.SEMANTIC_SCHOLAR).api_key is None
    finally:
        i.close()


def test_build_source_clients_covers_every_source(infra: SourceInfra) -> None:
    clients = build_source_clients(infra, retrieval=None)
    assert list(clients) == list(Source)
    assert all(c.name is s for s, c in clients.items())


def test_user_agent_is_generic(infra: SourceInfra) -> None:
    ua = infra.http.headers["User-Agent"]
    assert ua == "mlsec-research-planner/0.1" and "@" not in ua


@pytest.mark.parametrize(
    ("model", "field", "value"),
    [
        (ArxivSourceConfig, "min_interval_s", 2.9),
        (ArxivSourceConfig, "max_concurrent", 2),
        (SemanticScholarSourceConfig, "min_interval_s", 0.5),
        (SemanticScholarSourceConfig, "max_concurrent", 4),
        (OpenAlexSourceConfig, "min_interval_s", 0.0),
    ],
)
def test_source_limits_cannot_be_relaxed(model: type, field: str, value: float) -> None:
    with pytest.raises(ValidationError):
        model(**{field: value})
