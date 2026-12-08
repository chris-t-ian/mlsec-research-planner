"""Process-wide rate limiter for one external service (skeleton)."""

from __future__ import annotations


class RateLimiter:
    """At most one request every `min_interval_s` seconds and at most `max_concurrent`
    requests in flight. One instance per service, shared by all workers (arXiv: 3 s;
    Semantic Scholar: about 1 s and 3 concurrent).
    """

    def __init__(self, min_interval_s: float, max_concurrent: int) -> None:
        self.min_interval_s = min_interval_s
        self.max_concurrent = max_concurrent

    def acquire(self) -> None:
        """Block until a request may start (interval and concurrency limit)."""
        raise NotImplementedError

    def release(self) -> None:
        """Mark a request started with `acquire` as finished."""
        raise NotImplementedError
