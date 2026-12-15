"""Cluster bootstrap (mlsec_planner.benchmark.stats): pure, seeded."""

from __future__ import annotations

import pytest

from mlsec_planner.benchmark.stats import cluster_bootstrap

CLUSTERS = [[1, 1, 0], [0, 0, 1], [1, 1, 1], [0, 1, 0]]


def test_same_seed_same_result_and_other_seed_differs() -> None:
    a = cluster_bootstrap(CLUSTERS, seed=3)
    assert a == cluster_bootstrap(CLUSTERS, seed=3)
    values = [[0.1 * i, 0.37 * i, 1.0 / (i + 1)] for i in range(1, 7)]
    assert cluster_bootstrap(values, seed=3) != cluster_bootstrap(values, seed=4)


def test_ci_contains_the_point_estimate() -> None:
    r = cluster_bootstrap(CLUSTERS, seed=0)
    assert r.estimate == pytest.approx(7 / 12)
    assert r.low is not None and r.high is not None
    assert r.low <= r.estimate <= r.high
    assert (r.n_items, r.n_runs) == (4, 12)


def test_one_item_has_no_ci() -> None:
    r = cluster_bootstrap([[1, 0, 1]])
    assert (r.low, r.high, r.n_items, r.n_runs) == (None, None, 1, 3)
    assert r.estimate == pytest.approx(2 / 3)
    assert "no CI" in r.format() and "1 items, 3 runs" in r.format()


def test_no_runs_and_empty_clusters() -> None:
    r = cluster_bootstrap([[], []])
    assert (r.estimate, r.low, r.n_items, r.n_runs) == (None, None, 0, 0)
    assert cluster_bootstrap([[], [1.0, 0.0], [1.0]]).n_items == 2  # empty cluster dropped


def test_all_equal_values_give_a_point_interval() -> None:
    r = cluster_bootstrap([[1, 1], [1], [1, 1, 1]])
    assert (r.estimate, r.low, r.high) == (1.0, 1.0, 1.0)
    r = cluster_bootstrap([[0.25, 0.25], [0.25]])
    assert r.low == pytest.approx(0.25) and r.high == pytest.approx(0.25)


def test_wider_spread_between_items_gives_a_wider_interval() -> None:
    narrow = cluster_bootstrap([[0.5, 0.5]] * 4, seed=1)
    wide = cluster_bootstrap([[1, 1], [0, 0], [1, 1], [0, 0]], seed=1)
    assert narrow.high is not None and narrow.low is not None
    assert wide.high is not None and wide.low is not None
    assert wide.high - wide.low > narrow.high - narrow.low


def test_resamples_and_confidence_are_validated_and_used() -> None:
    with pytest.raises(ValueError):
        cluster_bootstrap(CLUSTERS, n_resamples=0)
    with pytest.raises(ValueError):
        cluster_bootstrap(CLUSTERS, confidence=1.0)
    ninety = cluster_bootstrap(CLUSTERS, confidence=0.5, seed=0)
    ninety_five = cluster_bootstrap(CLUSTERS, confidence=0.95, seed=0)
    assert ninety.low is not None and ninety_five.low is not None
    assert ninety.low >= ninety_five.low


def test_format_with_ci_and_percent() -> None:
    r = cluster_bootstrap(CLUSTERS, seed=0)
    assert r.format().startswith("0.583 [") and r.format().endswith("(4 items, 12 runs)")
    assert "58.3%" in r.format(percent=True) or "58%" in r.format(percent=True)
    assert cluster_bootstrap([]).format() == "- (0 items, 0 runs)"
