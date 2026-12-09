"""ResponseCache: SQLite raw-body cache keyed by (source, normalised request), secret-free."""

from __future__ import annotations

from pathlib import Path

import pytest

from mlsec_planner.contracts import Source
from mlsec_planner.tools.sources.cache import ResponseCache, normalise_request

URL = "https://api.example.test/search"
SECRET = "sk-test-secret-123"


class Now:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


def test_key_ignores_param_order_and_secrets() -> None:
    k1 = ResponseCache.key(Source.OPENALEX, "GET", URL, {"search": "x", "api_key": "a", "page": 1})
    k2 = ResponseCache.key(Source.OPENALEX, "get", URL + "/", {"page": "1", "search": "x"})
    k3 = ResponseCache.key(Source.OPENALEX, "GET", URL, {"search": "x", "API_KEY": "b", "page": 1})
    assert k1 == k2 == k3


def test_key_differs_by_source_and_params() -> None:
    base = ResponseCache.key(Source.ARXIV, "GET", URL, {"q": "a"})
    assert base != ResponseCache.key(Source.SEMANTIC_SCHOLAR, "GET", URL, {"q": "a"})
    assert base != ResponseCache.key(Source.ARXIV, "GET", URL, {"q": "b"})
    assert base != ResponseCache.key(Source.ARXIV, "GET", URL, {"q": ["a", "b"]})


def test_normalised_request_has_no_secrets() -> None:
    text = normalise_request("GET", URL, {"q": "x", "api_key": SECRET, "key": SECRET})
    assert SECRET not in text
    assert '"q"' in text


def test_roundtrip_and_persistence(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "sources.sqlite3"
    now = Now()
    cache = ResponseCache(path, now=now)
    key = ResponseCache.key(Source.ARXIV, "GET", URL, {"q": "x"})
    assert cache.get(Source.ARXIV, key) is None
    cache.put(Source.ARXIV, key, normalise_request("GET", URL, {"q": "x"}), "<feed/>")
    again = ResponseCache(path, now=now)  # new instance, same file
    hit = again.get(Source.ARXIV, key)
    assert hit is not None
    assert (hit.body, hit.status, hit.fetched_at) == ("<feed/>", 200, now.t)
    assert again.get(Source.SEMANTIC_SCHOLAR, key) is None  # source is part of the key
    assert len(again) == 1


def test_max_age(tmp_path: Path) -> None:
    now = Now()
    cache = ResponseCache(tmp_path / "c.sqlite3", now=now)
    cache.put(Source.ARXIV, "k", "{}", "body")
    now.t += 100
    assert cache.get(Source.ARXIV, "k", max_age_s=200) is not None
    assert cache.get(Source.ARXIV, "k", max_age_s=50) is None
    assert cache.get(Source.ARXIV, "k", max_age_s=None) is not None


def test_overwrite_keeps_one_row(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path / "c.sqlite3")
    cache.put(Source.ARXIV, "k", "{}", "old")
    cache.put(Source.ARXIV, "k", "{}", "new")
    hit = cache.get(Source.ARXIV, "k")
    assert hit is not None and hit.body == "new"
    assert len(cache) == 1


@pytest.mark.parametrize("status", [301, 404, 429, 500])
def test_only_successes_are_stored(tmp_path: Path, status: int) -> None:
    cache = ResponseCache(tmp_path / "c.sqlite3")
    with pytest.raises(ValueError):
        cache.put(Source.ARXIV, "k", "{}", "body", status=status)


def test_secrets_never_reach_the_file(tmp_path: Path) -> None:
    path = tmp_path / "c.sqlite3"
    cache = ResponseCache(path)
    params = {"search": "x", "api_key": SECRET}
    key = ResponseCache.key(Source.OPENALEX, "GET", URL, params)
    cache.put(Source.OPENALEX, key, normalise_request("GET", URL, params), '{"results": []}')
    assert SECRET.encode() not in path.read_bytes()
