"""Statistics helpers (``mlsec_planner.abtest.stats``)."""

from __future__ import annotations

import pytest

from mlsec_planner.abtest.stats import accuracy, bootstrap_mean, cohens_kappa, paired_bootstrap


def test_bootstrap_is_reproducible_with_seed() -> None:
    a = [0.1, 0.5, 0.9, 0.3, 0.7, 0.2, 1.0, 0.0]
    b = [0.0, 0.4, 0.8, 0.5, 0.6, 0.2, 0.9, 0.1]
    e1 = paired_bootstrap(a, b, n_resamples=2000, seed=42)
    e2 = paired_bootstrap(a, b, n_resamples=2000, seed=42)
    e3 = paired_bootstrap(a, b, n_resamples=2000, seed=43)
    assert e1 == e2
    assert (e1.ci_low, e1.ci_high) != (e3.ci_low, e3.ci_high)
    assert bootstrap_mean(a, seed=7) == bootstrap_mean(a, seed=7)


def test_paired_bootstrap_values() -> None:
    a = [0.1, 0.5, 0.9, 0.3, 0.7, 0.2, 1.0, 0.0]
    b = [0.0, 0.4, 0.8, 0.5, 0.6, 0.2, 0.9, 0.1]
    e = paired_bootstrap(a, b, n_resamples=10_000, seed=0)
    assert e.n == 8
    assert e.mean == pytest.approx(sum(x - y for x, y in zip(a, b, strict=True)) / 8)
    assert e.ci_low is not None and e.ci_high is not None
    assert e.ci_low <= e.mean <= e.ci_high
    # identical arms: zero difference, degenerate CI
    same = paired_bootstrap(a, a)
    assert same.mean == same.ci_low == same.ci_high == 0.0
    # constant shift: CI collapses on the shift
    shifted = paired_bootstrap([x + 0.2 for x in b], b)
    assert shifted.ci_low == pytest.approx(0.2) and shifted.ci_high == pytest.approx(0.2)


def test_bootstrap_edge_cases() -> None:
    assert paired_bootstrap([], []).n == 0
    assert paired_bootstrap([], []).mean is None
    one = paired_bootstrap([1.0], [0.0])
    assert one.n == 1 and one.mean == 1.0 and one.ci_low is None
    with pytest.raises(ValueError):
        paired_bootstrap([1.0], [1.0, 2.0])


def test_accuracy_and_cohens_kappa() -> None:
    a = ["s", "s", "u", "p", "s", "u"]
    b = ["s", "u", "u", "p", "s", "s"]
    assert accuracy(a, b) == pytest.approx(4 / 6)
    # p_e = (3/6)(3/6) + (2/6)(2/6) + (1/6)(1/6) = 14/36
    assert cohens_kappa(a, b) == pytest.approx((4 / 6 - 14 / 36) / (1 - 14 / 36))
    assert cohens_kappa(["s", "u"], ["s", "u"]) == 1.0
    assert cohens_kappa(["s", "s"], ["s", "s"]) == 1.0
    assert cohens_kappa(["s", "u"], ["u", "s"]) == pytest.approx(-1.0)
    assert cohens_kappa([], []) is None and accuracy([], []) is None
    with pytest.raises(ValueError):
        cohens_kappa(["s"], [])
