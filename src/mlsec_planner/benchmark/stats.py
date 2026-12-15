"""Seeded cluster bootstrap for benchmark rates and means.

Pure functions, no I/O. The clusters are benchmark items; the values are the per-run outcomes
of one item (0/1 for a rate, a number for a mean). One resample picks items with replacement,
then picks runs with replacement within each chosen item, and takes the pooled mean. The CI is
the percentile interval over the resamples."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from pydantic import BaseModel

DEFAULT_RESAMPLES = 2000
DEFAULT_CONFIDENCE = 0.95


class BootstrapResult(BaseModel):
    estimate: float | None  # pooled mean over all runs; None: no runs
    low: float | None  # None: fewer than 2 items, no CI
    high: float | None
    n_items: int
    n_runs: int

    @property
    def has_ci(self) -> bool:
        return self.low is not None and self.high is not None

    def format(self, digits: int = 3, percent: bool = False) -> str:
        """'0.667 [0.250, 1.000] (3 items, 9 runs)', or '... no CI (...)'."""

        def num(x: float) -> str:
            return f"{x * 100:.{max(digits - 2, 0)}f}%" if percent else f"{x:.{digits}f}"

        counts = f"{self.n_items} items, {self.n_runs} runs"
        if self.estimate is None:
            return f"- ({counts})"
        if not self.has_ci:
            return f"{num(self.estimate)}, no CI ({counts})"
        assert self.low is not None and self.high is not None
        return f"{num(self.estimate)} [{num(self.low)}, {num(self.high)}] ({counts})"


def cluster_bootstrap(
    clusters: Sequence[Sequence[float]],
    *,
    n_resamples: int = DEFAULT_RESAMPLES,
    seed: int = 0,
    confidence: float = DEFAULT_CONFIDENCE,
) -> BootstrapResult:
    """Percentile CI of the pooled mean. Empty clusters (items without any observation) are
    dropped. With fewer than 2 items there is no CI (low and high None). Same seed, same
    result."""
    if n_resamples < 1:
        raise ValueError("n_resamples must be at least 1")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be in (0, 1)")
    data = [np.asarray(c, dtype=float) for c in clusters if len(c) > 0]
    n_runs = sum(len(c) for c in data)
    if not data:
        return BootstrapResult(estimate=None, low=None, high=None, n_items=0, n_runs=0)
    estimate = float(np.concatenate(data).mean())
    if len(data) < 2:
        return BootstrapResult(
            estimate=estimate, low=None, high=None, n_items=len(data), n_runs=n_runs
        )
    rng = np.random.default_rng(seed)
    means = np.empty(n_resamples)
    for i in range(n_resamples):
        total = 0.0
        count = 0
        for k in rng.integers(0, len(data), size=len(data)):
            runs = data[k]
            total += rng.choice(runs, size=len(runs), replace=True).sum()
            count += len(runs)
        means[i] = total / count
    tail = (1 - confidence) / 2 * 100
    low, high = np.percentile(means, [tail, 100 - tail])
    return BootstrapResult(
        estimate=estimate, low=float(low), high=float(high), n_items=len(data), n_runs=n_runs
    )
