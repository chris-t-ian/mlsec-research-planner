"""Rate limiter for one external service, shared by all literature workers of a process.

No module-level instances: the source factory creates one limiter per service and injects it
into every client (tools.sources.factory).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager


class RateLimiter:
    """At most one request start every `min_interval_s` seconds and at most `max_concurrent`
    requests in flight. One instance per service, shared by all workers (arXiv: 3 s and 1;
    Semantic Scholar: about 1 s and 3 concurrent). Thread-safe.

    Start times are reserved under a lock (each caller gets the next free slot and sleeps
    outside the lock), so concurrent callers are spaced exactly `min_interval_s` apart.
    `clock` and `sleep` are injectable for tests (monotonic seconds).
    """

    def __init__(
        self,
        min_interval_s: float,
        max_concurrent: int,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if min_interval_s < 0 or max_concurrent < 1:
            raise ValueError("min_interval_s must be >= 0 and max_concurrent >= 1")
        self.min_interval_s = min_interval_s
        self.max_concurrent = max_concurrent
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(max_concurrent)
        self._next_start: float | None = None

    def acquire(self) -> None:
        """Block until a request may start (interval and concurrency limit)."""
        self._slots.acquire()
        try:
            with self._lock:
                now = self._clock()
                start = now if self._next_start is None else max(now, self._next_start)
                self._next_start = start + self.min_interval_s
            if start > now:
                self._sleep(start - now)
        except BaseException:
            self._slots.release()
            raise

    def release(self) -> None:
        """Mark a request started with `acquire` as finished."""
        self._slots.release()

    def defer(self, seconds: float) -> None:
        """Push the next free start time at least `seconds` into the future (Retry-After):
        every worker of this service waits, not only the one that got the 429."""
        with self._lock:
            until = self._clock() + max(0.0, seconds)
            if self._next_start is None or self._next_start < until:
                self._next_start = until

    @contextmanager
    def slot(self) -> Iterator[None]:
        """``with limiter.slot(): ...`` = acquire, then release on exit."""
        self.acquire()
        try:
            yield
        finally:
            self.release()


__all__ = ["RateLimiter"]
