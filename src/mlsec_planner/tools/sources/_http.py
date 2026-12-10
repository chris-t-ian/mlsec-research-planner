"""Shared HTTP plumbing of the literature sources: rate limit, retries, cache, demo mode.

Every request of an HTTP source goes through :meth:`HttpFetcher.get`:

1. Cache lookup (demo mode: any age, a miss is a ToolError and nothing is sent).
2. The shared per-source RateLimiter (interval + concurrency).
3. tenacity retries on 429, 5xx, timeouts and connection errors: exponential backoff with
   full jitter, ``uniform(0, min(backoff_max_s, backoff_base_s * 2**n))``; a Retry-After
   header (seconds or HTTP date) is honoured instead, and also defers the shared limiter.
4. A success is cached as the raw body, but only after the caller's ``validate`` callback
   accepted it (a 200 with an HTML or garbage body must not poison the cache).
   Every failure becomes a ToolError, never an exception.

Clock, sleep, randomness and the HTTP transport are injectable, so tests are offline and fast.
"""

from __future__ import annotations

import logging
import random
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC
from email.utils import parsedate_to_datetime
from typing import Literal

import httpx
from tenacity import RetryCallState, Retrying, retry_if_exception_type, stop_after_attempt

from mlsec_planner.config import HttpSourceConfig
from mlsec_planner.contracts import Source, ToolError
from mlsec_planner.tools.sources.cache import (
    SECRET_PARAMS,
    Params,
    ResponseCache,
    normalise_request,
)
from mlsec_planner.tools.sources.rate_limit import RateLimiter

logger = logging.getLogger(__name__)

ErrorKind = Literal["rate_limited", "timeout", "http", "parse", "not_found", "budget"]
DEMO_MISS = "not cached in demo mode"


# "_" and "-" in a name also match their percent-encoded form (api%5Fkey, x%2Dapi%2Dkey).
_NAMES = "|".join(
    re.sub(r"\\?[_-]", "(?:[_-]|%5F|%2D)", re.escape(n)) for n in sorted(SECRET_PARAMS)
)
_BOUND = r"(?<![A-Za-z0-9])"  # "monkey: x" is not a "key" pair
_SECRET_QUERY = re.compile(rf"(?i)({_BOUND}(?:{_NAMES})(?:=|%3D))[^&\s\"'>]*")
_SECRET_HEADER = re.compile(
    rf"(?i)({_BOUND}(?:{_NAMES})['\"]?\s*[:,]\s*(?:b(?=['\"]))?['\"]?)[^'\"\s,)\]}}]+"
)
_AUTH_HEADER = re.compile(
    rf"(?i)({_BOUND}authorization['\"]?\s*[:=,]\s*(?:b(?=['\"]))?['\"]?(?:(?:bearer|basic|token)\s+)?)"
    rf"[^'\"\s,)\]}}]+"
)
REDACTED = "***"
_LOGGER_NAMES = (
    "httpx",
    "httpcore",
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.connection",
    "httpcore.proxy",
    "httpcore.socks",
)


def redact(text: str) -> str:
    """Mask secret query params (and header-like name: value pairs) in a log text."""
    text = _SECRET_QUERY.sub(rf"\1{REDACTED}", text)
    text = _SECRET_HEADER.sub(rf"\1{REDACTED}", text)
    return _AUTH_HEADER.sub(rf"\1{REDACTED}", text)


class SecretRedactingFilter(logging.Filter):
    """Masks SECRET_PARAMS in records of the HTTP libraries (message and args)."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            message = str(record.msg)
        masked = redact(message)
        if masked != message or record.args:
            record.msg = masked
            record.args = None
        return True


def install_secret_redaction() -> None:
    """Idempotently attach the redacting filter to the httpx/httpcore loggers. Independent of
    configure_logging: a logger filter runs before any handler, whatever the level."""
    names = set(_LOGGER_NAMES) | {
        n for n in logging.root.manager.loggerDict if n.startswith(("httpx.", "httpcore."))
    }
    for name in names:
        lg = logging.getLogger(name)
        if not any(isinstance(f, SecretRedactingFilter) for f in lg.filters):
            lg.addFilter(SecretRedactingFilter())


@dataclass(frozen=True)
class Fetched:
    """A successful response body (live or from the cache)."""

    body: str
    from_cache: bool
    headers: Mapping[str, str] = field(default_factory=dict)  # empty for cache hits


class _Retryable(Exception):
    def __init__(self, kind: ErrorKind, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retry_after = retry_after


class _Fatal(Exception):
    def __init__(self, kind: ErrorKind, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retryable = retryable


def parse_retry_after(value: str | None, now: Callable[[], float] = time.time) -> float | None:
    """Seconds to wait from a Retry-After header (delta-seconds or HTTP date); None if absent
    or unparsable."""
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, when.timestamp() - now())


@dataclass
class HttpRuntime:
    """Injectable side effects (tests replace them)."""

    sleep: Callable[[float], None] = time.sleep
    rng: random.Random = field(default_factory=random.Random)
    now: Callable[[], float] = time.time


class HttpFetcher:
    """GET requests to one source with limiter, retries, cache and demo mode."""

    def __init__(
        self,
        source: Source,
        cfg: HttpSourceConfig,
        http: httpx.Client,
        limiter: RateLimiter,
        cache: ResponseCache,
        *,
        demo_mode: bool,
        cache_ttl_s: float | None,
        runtime: HttpRuntime | None = None,
    ) -> None:
        self.source = source
        self.cfg = cfg
        self.http = http
        self.limiter = limiter
        self.cache = cache
        self.demo_mode = demo_mode
        self.cache_ttl_s = cache_ttl_s
        self.rt = runtime or HttpRuntime()
        install_secret_redaction()

    # -- helpers -----------------------------------------------------------------------

    def error(self, kind: ErrorKind, message: str, retryable: bool, query: str | None) -> ToolError:
        return ToolError(
            source=self.source,
            kind=kind,
            retryable=retryable,
            message=message[:500],
            query=query[:300] if query else None,
        )

    def _wait(self, state: RetryCallState) -> float:
        exc = state.outcome.exception() if state.outcome else None
        if isinstance(exc, _Retryable) and exc.retry_after is not None:
            return exc.retry_after
        n = state.attempt_number - 1
        cap = min(self.cfg.backoff_max_s, self.cfg.backoff_base_s * (2**n))
        return self.rt.rng.uniform(0, cap)

    def _attempt(
        self,
        url: str,
        params: Params,
        headers: Mapping[str, str],
        on_rate_limited: Callable[[Mapping[str, str]], None] | None = None,
    ) -> httpx.Response:
        with self.limiter.slot():
            try:
                resp = self.http.get(
                    url, params=dict(params), headers=dict(headers), timeout=self.cfg.timeout_s
                )
            except httpx.TimeoutException as exc:
                raise _Retryable("timeout", f"{self.source.value} timed out") from exc
            except httpx.TransportError as exc:
                raise _Retryable("http", f"{self.source.value} connection failed") from exc
        status = resp.status_code
        if status == 429 and on_rate_limited is not None:
            try:
                on_rate_limited(dict(resp.headers))
            except Exception:
                logger.exception("%s: on_rate_limited hook failed", self.source.value)
        if status == 429 or status >= 500:
            retry_after = parse_retry_after(resp.headers.get("Retry-After"), self.rt.now)
            if retry_after is not None:
                if retry_after > self.cfg.max_retry_after_s:
                    # Fail fast for this call, but keep every other worker off the service
                    # for the advertised back-off (capped at twice the patience limit).
                    pause = min(retry_after, self.cfg.max_retry_after_s * 2)
                    logger.warning(
                        "%s asked to retry after %.0f s (> max_retry_after_s %.0f): failing "
                        "fast, deferring the shared limiter by %.0f s",
                        self.source.value,
                        retry_after,
                        self.cfg.max_retry_after_s,
                        pause,
                    )
                    self.limiter.defer(pause)
                    raise _Fatal(
                        "rate_limited",
                        f"{self.source.value} asked to retry after {retry_after:.0f} s",
                        retryable=True,
                    )
                self.limiter.defer(retry_after)
            kind: ErrorKind = "rate_limited" if status == 429 else "http"
            raise _Retryable(kind, f"{self.source.value} returned HTTP {status}", retry_after)
        if status == 404:
            raise _Fatal("not_found", f"{self.source.value} returned HTTP 404")
        if status >= 400:
            raise _Fatal("http", f"{self.source.value} returned HTTP {status}")
        return resp

    # -- public ------------------------------------------------------------------------

    def get(
        self,
        url: str,
        params: Params,
        *,
        query: str | None = None,
        headers: Mapping[str, str] | None = None,
        validate: Callable[[str], object] | None = None,
        on_rate_limited: Callable[[Mapping[str, str]], None] | None = None,
    ) -> Fetched | ToolError:
        """GET ``url`` with ``params``; never raises. ``query`` is the user query for the
        ToolError. Secrets belong in ``params`` (stripped from the cache key) or ``headers``
        (never cached), never in ``url``. ``validate(body)`` is called on live bodies and must
        raise if the body is unusable; such a body is returned but not cached.
        ``on_rate_limited(headers)`` is called with the response headers of every 429."""
        if "?" in url:
            raise ValueError("pass query parameters via params, not in the url")
        key = ResponseCache.key(self.source, "GET", url, params)
        try:
            hit = self.cache.get(
                self.source, key, max_age_s=None if self.demo_mode else self.cache_ttl_s
            )
        except Exception:
            logger.exception("%s: cache read failed", self.source.value)
            hit = None
        if hit is not None:
            return Fetched(body=hit.body, from_cache=True)
        if self.demo_mode:
            return self.error("not_found", DEMO_MISS, retryable=False, query=query)

        retrying = Retrying(
            retry=retry_if_exception_type(_Retryable),
            stop=stop_after_attempt(self.cfg.max_retries + 1),
            wait=self._wait,
            sleep=self.rt.sleep,
            reraise=True,
        )
        try:
            resp = retrying(self._attempt, url, params, headers or {}, on_rate_limited)
        except _Retryable as exc:
            logger.warning("%s: giving up after retries: %s", self.source.value, exc.message)
            return self.error(exc.kind, exc.message, retryable=True, query=query)
        except _Fatal as exc:
            logger.warning("%s: %s", self.source.value, exc.message)
            return self.error(exc.kind, exc.message, retryable=exc.retryable, query=query)
        except Exception:
            logger.exception("%s: request failed", self.source.value)
            return self.error("http", f"{self.source.value} request failed", False, query)

        body = resp.text
        if validate is not None:
            try:
                validate(body)
            except Exception:
                logger.warning("%s: response failed validation, not cached", self.source.value)
                return Fetched(body=body, from_cache=False, headers=dict(resp.headers))
        try:
            self.cache.put(
                self.source, key, normalise_request("GET", url, params), body, resp.status_code
            )
        except Exception:
            logger.exception("%s: cache write failed", self.source.value)
        return Fetched(body=body, from_cache=False, headers=dict(resp.headers))


__all__ = [
    "DEMO_MISS",
    "Fetched",
    "HttpFetcher",
    "HttpRuntime",
    "SecretRedactingFilter",
    "install_secret_redaction",
    "parse_retry_after",
    "redact",
]
