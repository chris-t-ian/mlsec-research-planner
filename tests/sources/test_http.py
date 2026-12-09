"""HttpFetcher: retries with full jitter, Retry-After, typed errors, cache, demo mode.

Offline: httpx.MockTransport with scripted responses; sleep and randomness are fakes.
"""

from __future__ import annotations

import itertools
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from mlsec_planner.config import HttpSourceConfig
from mlsec_planner.contracts import Source, ToolError
from mlsec_planner.tools.sources._http import (
    DEMO_MISS,
    Fetched,
    HttpFetcher,
    HttpRuntime,
    parse_retry_after,
)
from mlsec_planner.tools.sources.cache import ResponseCache, normalise_request
from mlsec_planner.tools.sources.rate_limit import RateLimiter

URL = "https://api.example.test/search"
SECRET = "sk-test-secret-123"
CFG = HttpSourceConfig(
    base_url=URL,
    min_interval_s=0.0,
    max_concurrent=3,
    max_retries=3,
    backoff_base_s=2.0,
    backoff_max_s=5.0,
    max_retry_after_s=60.0,
)


class MaxRng(random.Random):
    """uniform() returns its upper bound, so backoff caps are observable."""

    def uniform(self, a: float, b: float) -> float:
        return b


class Script:
    """MockTransport handler answering from a list of responses / exceptions."""

    def __init__(self, *steps: httpx.Response | Exception) -> None:
        self.steps = list(steps)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        if isinstance(step, Exception):
            raise step
        return step


class Env:
    def __init__(self, tmp_path: Path, script: Script, **kw: Any) -> None:
        self.script = script
        self.sleeps: list[float] = []
        self.now = 1_000_000.0
        self.http = httpx.Client(transport=httpx.MockTransport(script))
        self.cache = ResponseCache(tmp_path / "c.sqlite3", now=lambda: self.now)
        self.limiter = RateLimiter(0.0, 3, sleep=self.sleeps.append)
        rt = HttpRuntime(
            sleep=self.sleeps.append, rng=kw.pop("rng", MaxRng()), now=lambda: self.now
        )
        self.fetcher = HttpFetcher(
            Source.SEMANTIC_SCHOLAR,
            kw.pop("cfg", CFG),
            self.http,
            self.limiter,
            self.cache,
            demo_mode=kw.pop("demo_mode", False),
            cache_ttl_s=kw.pop("cache_ttl_s", 3600.0),
            runtime=rt,
        )

    def get(self, params: dict[str, Any] | None = None, **kw: Any) -> Fetched | ToolError:
        return self.fetcher.get(URL, params or {"query": "q"}, query="user query", **kw)


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Any]:
    made: list[Env] = []

    def make(*steps: httpx.Response | Exception, **kw: Any) -> Env:
        e = Env(tmp_path, Script(*steps), **kw)
        made.append(e)
        return e

    yield make
    for e in made:
        e.http.close()


def ok(body: str = '{"data": []}', **headers: str) -> httpx.Response:
    return httpx.Response(200, text=body, headers=headers)


def status(code: int, **headers: str) -> httpx.Response:
    return httpx.Response(code, text="error page", headers=headers)


# --------------------------------------------------------------------------- success + cache


def test_success_is_cached_and_reused(env: Any) -> None:
    e = env(ok('{"x": 1}', **{"X-Test": "1"}))
    first = e.get()
    assert isinstance(first, Fetched)
    assert (first.body, first.from_cache, first.headers["x-test"]) == ('{"x": 1}', False, "1")
    second = e.get()
    assert isinstance(second, Fetched) and second.from_cache and second.body == '{"x": 1}'
    assert len(e.script.requests) == 1


def test_stale_cache_is_refetched_in_live_mode(env: Any) -> None:
    e = env(ok("old"), cache_ttl_s=60.0)
    e.get()
    e.now += 61
    e.script.steps = [ok("new")]
    res = e.get()
    assert isinstance(res, Fetched) and res.body == "new" and not res.from_cache
    assert len(e.script.requests) == 2


def test_secret_params_reach_the_server_but_not_the_cache(env: Any, tmp_path: Path) -> None:
    e = env(ok())
    e.get({"query": "q", "api_key": SECRET})
    assert e.script.requests[0].url.params["api_key"] == SECRET
    assert SECRET.encode() not in (tmp_path / "c.sqlite3").read_bytes()
    hit = e.get({"query": "q", "api_key": "another-key"})  # same key without the secret
    assert isinstance(hit, Fetched) and hit.from_cache


def test_headers_are_sent_and_never_cached(env: Any, tmp_path: Path) -> None:
    e = env(ok())
    e.get(headers={"x-api-key": SECRET})
    assert e.script.requests[0].headers["x-api-key"] == SECRET
    assert SECRET.encode() not in (tmp_path / "c.sqlite3").read_bytes()


def test_query_string_in_url_is_refused(env: Any) -> None:
    e = env(ok())
    with pytest.raises(ValueError):
        e.fetcher.get(URL + "?api_key=x", {})


# --------------------------------------------------------------------------- demo mode


def test_demo_mode_miss_is_a_tool_error_without_network(env: Any) -> None:
    e = env(ok(), demo_mode=True)
    res = e.get()
    assert isinstance(res, ToolError)
    assert (res.kind, res.retryable, res.message) == ("not_found", False, DEMO_MISS)
    assert res.source is Source.SEMANTIC_SCHOLAR and res.query == "user query"
    assert e.script.requests == []


def test_demo_mode_serves_old_cache_entries(env: Any) -> None:
    e = env(ok(), demo_mode=True)
    params = {"query": "q"}
    key = ResponseCache.key(Source.SEMANTIC_SCHOLAR, "GET", URL, params)
    e.cache.put(Source.SEMANTIC_SCHOLAR, key, normalise_request("GET", URL, params), "cached")
    e.now += 10 * 365 * 86400  # far beyond any TTL
    res = e.get(params)
    assert isinstance(res, Fetched) and res.body == "cached" and res.from_cache
    assert e.script.requests == []


# --------------------------------------------------------------------------- retries


def test_429_then_success_backs_off(env: Any) -> None:
    e = env(status(429), ok())
    res = e.get()
    assert isinstance(res, Fetched)
    assert e.sleeps == [2.0]  # full jitter upper bound for attempt 1: base * 2**0
    assert len(e.script.requests) == 2


def test_backoff_is_exponential_and_capped(env: Any) -> None:
    e = env(status(503))
    res = e.get()
    assert isinstance(res, ToolError)
    assert (res.kind, res.retryable) == ("http", True)
    assert e.sleeps == [2.0, 4.0, 5.0]  # 2, 4, min(5, 8)
    assert len(e.script.requests) == CFG.max_retries + 1


def test_full_jitter_stays_within_bounds(env: Any) -> None:
    e = env(status(500), rng=random.Random(7))
    e.get()
    caps = [2.0, 4.0, 5.0]
    assert len(e.sleeps) == 3
    assert all(0 <= s <= c for s, c in zip(e.sleeps, caps, strict=True))


def test_retry_after_seconds_is_honoured_and_defers_the_limiter(env: Any) -> None:
    e = env(status(429, **{"Retry-After": "7"}), ok())
    deferred: list[float] = []
    original = e.limiter.defer
    e.limiter.defer = lambda s: (deferred.append(s), original(s))  # type: ignore[method-assign]
    res = e.get()
    assert isinstance(res, Fetched)
    assert 7.0 in e.sleeps
    assert deferred == [7.0]


def test_too_long_retry_after_gives_up(env: Any) -> None:
    e = env(status(429, **{"Retry-After": "3600"}))
    res = e.get()
    assert isinstance(res, ToolError)
    assert (res.kind, res.retryable) == ("rate_limited", True)
    assert len(e.script.requests) == 1


def test_persistent_429_is_rate_limited(env: Any) -> None:
    e = env(status(429))
    res = e.get()
    assert isinstance(res, ToolError) and res.kind == "rate_limited" and res.retryable


def test_timeouts_retry_then_fail_as_timeout(env: Any) -> None:
    e = env(httpx.ReadTimeout("slow"))
    res = e.get()
    assert isinstance(res, ToolError) and (res.kind, res.retryable) == ("timeout", True)
    assert len(e.script.requests) == CFG.max_retries + 1


def test_connection_error_then_success(env: Any) -> None:
    e = env(httpx.ConnectError("down"), ok())
    assert isinstance(e.get(), Fetched)


@pytest.mark.parametrize(("code", "kind"), [(404, "not_found"), (400, "http"), (403, "http")])
def test_client_errors_are_not_retried(env: Any, code: int, kind: str) -> None:
    e = env(status(code))
    res = e.get()
    assert isinstance(res, ToolError) and (res.kind, res.retryable) == (kind, False)
    assert len(e.script.requests) == 1
    assert len(e.cache) == 0


def test_error_messages_leak_no_url_or_secret(env: Any) -> None:
    e = env(status(500))
    res = e.get({"query": "q", "api_key": SECRET})
    assert isinstance(res, ToolError)
    assert SECRET not in res.message and "example.test" not in res.message


def test_zero_retries(env: Any) -> None:
    e = env(status(503), cfg=CFG.model_copy(update={"max_retries": 0}))
    assert isinstance(e.get(), ToolError)
    assert len(e.script.requests) == 1 and e.sleeps == []


# --------------------------------------------------------------------------- Retry-After parsing


def test_parse_retry_after() -> None:
    assert parse_retry_after("5") == 5.0
    assert parse_retry_after("-3") == 0.0
    assert parse_retry_after(None) is None
    assert parse_retry_after("soon") is None
    when = "Wed, 21 Oct 2015 07:28:00 GMT"  # 1445412480
    assert parse_retry_after(when, now=lambda: 1445412480 - 30) == pytest.approx(30.0)
    assert parse_retry_after(when, now=lambda: 1445412480 + 30) == 0.0


# --------------------------------------------------------------------------- 429 patience


def test_retry_after_at_the_cap_is_honoured_not_exceeded(env: Any) -> None:
    e = env(status(429, **{"Retry-After": "60"}), ok())  # CFG.max_retry_after_s == 60
    assert isinstance(e.get(), Fetched)
    assert 60.0 in e.sleeps and max(e.sleeps) == 60.0


def test_retry_after_replaces_jitter_backoff(env: Any) -> None:
    e = env(status(429, **{"Retry-After": "3"}), status(429), ok())
    assert isinstance(e.get(), Fetched)
    assert 3.0 in e.sleeps  # header wins over the jitter cap (2.0)
    assert 2.0 not in e.sleeps
    assert 4.0 in e.sleeps  # no header: full-jitter upper bound for attempt 2 (MaxRng)


def test_every_retry_goes_through_the_shared_limiter(env: Any) -> None:
    e = env(status(429), status(429), ok())
    acquired: list[int] = []
    original = e.limiter.acquire
    e.limiter.acquire = lambda: (acquired.append(1), original())  # type: ignore[method-assign]
    assert isinstance(e.get(), Fetched)
    assert len(e.script.requests) == 3
    assert len(acquired) == 3  # first attempt and both retries


def test_retries_respect_min_interval_and_concurrency(tmp_path: Path) -> None:
    clock = [0.0]
    limiter_sleeps: list[float] = []

    def sleep(s: float) -> None:  # shared fake time for limiter and backoff
        limiter_sleeps.append(s)
        clock[0] += s

    script = Script(status(429), status(429), ok())
    starts: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        starts.append(clock[0])
        return script(request)

    limiter = RateLimiter(5.0, 1, clock=lambda: clock[0], sleep=sleep)
    cfg = CFG.model_copy(update={"backoff_base_s": 1.0, "backoff_max_s": 1.0})
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        fetcher = HttpFetcher(
            Source.SEMANTIC_SCHOLAR,
            cfg,
            http,
            limiter,
            ResponseCache(tmp_path / "c.sqlite3"),
            demo_mode=False,
            cache_ttl_s=None,
            runtime=HttpRuntime(sleep=sleep, rng=MaxRng(), now=lambda: clock[0]),
        )
        assert isinstance(fetcher.get(URL, {"query": "q"}), Fetched)
    # backoff is only 1 s, yet consecutive request starts are >= min_interval_s apart
    assert all(b - a >= 5.0 for a, b in itertools.pairwise(starts))
    assert len(starts) == 3


def test_retry_after_above_cap_fails_fast_but_defers_the_limiter(env: Any) -> None:
    e = env(status(429, **{"Retry-After": "90"}))  # cap 60 -> defer 90 (<= 2 x cap)
    deferred: list[float] = []
    e.limiter.defer = deferred.append  # type: ignore[method-assign]
    res = e.get()
    assert isinstance(res, ToolError) and res.kind == "rate_limited" and res.retryable
    assert len(e.script.requests) == 1 and e.sleeps == []
    assert deferred == [90.0]


def test_deferral_above_cap_is_itself_capped(env: Any) -> None:
    e = env(status(429, **{"Retry-After": "3600"}))
    deferred: list[float] = []
    e.limiter.defer = deferred.append  # type: ignore[method-assign]
    assert isinstance(e.get(), ToolError)
    assert deferred == [120.0]  # 2 x max_retry_after_s
