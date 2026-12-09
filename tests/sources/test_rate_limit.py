"""RateLimiter: interval spacing, concurrency cap, Retry-After deferral, thread safety."""

from __future__ import annotations

import threading
import time

import pytest

from mlsec_planner.tools.sources.rate_limit import RateLimiter


class FakeClock:
    def __init__(self, advance: bool = True) -> None:
        self.t = 0.0
        self.advance = advance
        self.sleeps: list[float] = []
        self._lock = threading.Lock()

    def __call__(self) -> float:
        return self.t

    def sleep(self, d: float) -> None:
        with self._lock:
            self.sleeps.append(d)
            if self.advance:
                self.t += d


def test_sequential_requests_are_spaced() -> None:
    clock = FakeClock()
    lim = RateLimiter(3.0, 1, clock=clock, sleep=clock.sleep)
    for _ in range(3):
        with lim.slot():
            pass
    assert clock.sleeps == [3.0, 3.0]


def test_no_wait_when_interval_has_passed() -> None:
    clock = FakeClock()
    lim = RateLimiter(1.0, 3, clock=clock, sleep=clock.sleep)
    with lim.slot():
        pass
    clock.t += 5
    with lim.slot():
        pass
    assert clock.sleeps == []


def test_defer_pushes_next_start() -> None:
    clock = FakeClock()
    lim = RateLimiter(1.0, 3, clock=clock, sleep=clock.sleep)
    with lim.slot():
        pass
    lim.defer(10.0)
    lim.defer(2.0)  # never shortens
    with lim.slot():
        pass
    assert clock.sleeps == [10.0]


def test_concurrent_callers_get_distinct_slots() -> None:
    # Clock frozen: each caller must reserve its own slot, spaced exactly 1 s apart.
    clock = FakeClock(advance=False)
    lim = RateLimiter(1.0, 10, clock=clock, sleep=clock.sleep)
    threads = [threading.Thread(target=lim.acquire) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(clock.sleeps) == [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]


def test_max_concurrent_is_never_exceeded() -> None:
    lim = RateLimiter(0.0, 3)
    lock = threading.Lock()
    in_flight = peak = 0

    def work() -> None:
        nonlocal in_flight, peak
        with lim.slot():
            with lock:
                in_flight += 1
                peak = max(peak, in_flight)
            time.sleep(0.02)
            with lock:
                in_flight -= 1

    threads = [threading.Thread(target=work) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert 1 <= peak <= 3


def test_failed_sleep_releases_the_slot() -> None:
    def interrupted(_: float) -> None:
        raise KeyboardInterrupt

    clock = FakeClock()
    lim = RateLimiter(5.0, 1, clock=clock, sleep=interrupted)
    with lim.slot():
        pass
    with pytest.raises(KeyboardInterrupt):
        lim.acquire()  # must wait (interval), the sleep is interrupted
    lim._sleep = clock.sleep
    got = threading.Event()
    t = threading.Thread(target=lambda: (lim.acquire(), got.set()), daemon=True)
    t.start()
    t.join(timeout=2)
    assert got.is_set()  # the slot was released, not leaked


def test_release_without_acquire_is_an_error() -> None:
    with pytest.raises(ValueError):
        RateLimiter(3.0, 1).release()


def test_invalid_arguments() -> None:
    with pytest.raises(ValueError):
        RateLimiter(-1.0, 1)
    with pytest.raises(ValueError):
        RateLimiter(1.0, 0)
