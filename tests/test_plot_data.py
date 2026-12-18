"""Pure data extraction for the eval figures, on synthetic summaries and replay reports."""

from __future__ import annotations

from typing import Any

import pytest

from mlsec_planner.benchmark.plot_data import (
    COST_METRIC,
    RATE_METRICS,
    PlotDataError,
    check_text,
    compare_points,
    cost_data,
    critic_groups,
    metric_point,
    overall_points,
    per_item_heatmap,
    short_config,
)


def _m(est: float | None, low: float | None, high: float | None, items: int, runs: int) -> Any:
    return {"estimate": est, "low": low, "high": high, "n_items": items, "n_runs": runs}


def _summary() -> dict[str, Any]:
    return {
        "overall": {
            "verdict_accuracy": _m(0.75, 0.5, 1.0, 2, 4),
            "expected_retrieval": _m(1.0, None, None, 1, 2),  # one item: no CI
            "citation": _m(None, None, None, 0, 0),  # no data
            # design_reached missing on purpose
            COST_METRIC: _m(0.02, 0.01, 0.03, 2, 3),
        },
        "per_item": {
            "x-01": {
                "verdict_accuracy": {"n": 2, "mean": 1.0},
                "expected_retrieval": {"n": 2, "mean": 1.0},
                "citation": {"n": 0, "mean": None},
                "design_reached": {"n": 2, "mean": 0.5},
            },
            "x-02": {
                "verdict_accuracy": {"n": 2, "mean": 0.5},
                "expected_retrieval": {"n": 0, "mean": None},
                "design_reached": {"n": 2, "mean": 1.0},
            },
        },
        "runs": [
            {"item_id": "x-01", "outcome": "ok", "cost_usd": 0.01},
            {"item_id": "x-01", "outcome": "ok", "cost_usd": 0.03},
            {"item_id": "x-01", "outcome": "skipped", "cost_usd": 0.0},
            {"item_id": "x-02", "outcome": "failed", "cost_usd": 0.5},
            {"item_id": "x-02", "outcome": "ok", "cost_usd": 0.02},
        ],
    }


def test_overall_points_keep_order_and_values() -> None:
    pts = overall_points(_summary())
    assert [p.key for p in pts] == list(RATE_METRICS)
    acc, ret, cit, des = pts
    assert (acc.estimate, acc.low, acc.high, acc.n_items, acc.n_runs) == (0.75, 0.5, 1.0, 2, 4)
    assert acc.has_ci and acc.note is None
    assert acc.counts == "2 items / 4 runs"
    assert ret.estimate == 1.0 and not ret.has_ci and ret.note == "no CI (1 item)"
    assert cit.estimate is None and cit.note == "no data"
    assert des.estimate is None and des.n_items == 0 and des.note == "no data"  # never 0


def test_metric_point_rejects_bad_shapes() -> None:
    with pytest.raises(PlotDataError):
        metric_point({}, "verdict_accuracy", "x")
    with pytest.raises(PlotDataError):
        metric_point({"overall": {"a": _m(0.5, 0.9, 0.1, 2, 2)}}, "a", "a")  # low > high
    with pytest.raises(PlotDataError):
        metric_point({"overall": {"a": _m("high", None, None, 2, 2)}}, "a", "a")  # type: ignore[arg-type]


def test_heatmap_marks_missing_cells_as_none() -> None:
    hm = per_item_heatmap(_summary())
    assert hm.items == ["x-01", "x-02"]
    assert hm.metrics == list(RATE_METRICS)
    assert hm.values[0] == [1.0, 1.0, None, 0.5]
    assert hm.ns[0] == [2, 2, 0, 2]
    assert hm.values[1] == [0.5, None, None, 1.0]  # n 0 and missing key: no data
    assert hm.ns[1] == [2, 0, 0, 2]


def test_heatmap_needs_items() -> None:
    with pytest.raises(PlotDataError):
        per_item_heatmap({"per_item": {}})


def test_cost_data_uses_ok_runs_and_summary_mean() -> None:
    cd = cost_data(_summary())
    assert cd.items == ["x-01", "x-02"]
    assert cd.costs == [[0.01, 0.03], [0.02]]
    assert cd.mean.estimate == 0.02 and cd.mean.low == 0.01 and cd.mean.high == 0.03


def test_cost_data_needs_runs() -> None:
    s = _summary()
    del s["runs"]
    with pytest.raises(PlotDataError):
        cost_data(s)


def test_compare_points_pairs_metrics() -> None:
    other = _summary()
    other["overall"]["verdict_accuracy"] = _m(0.25, 0.0, 0.5, 2, 4)
    pairs = compare_points(_summary(), other)
    assert [p.key for p in pairs] == list(RATE_METRICS)
    assert pairs[0].a.estimate == 0.75 and pairs[0].b.estimate == 0.25
    assert pairs[3].a.estimate is None and pairs[3].b.estimate is None


def _row(config: str, variant: str, status: str = "ok", **kw: Any) -> dict[str, Any]:
    return {"config": config, "variant": variant, "status": status, "repeat": 1, **kw}


def _report() -> dict[str, Any]:
    a, b = "critic_overclaim.md:vendor/model-a", "other.md:vendor/model-b"
    hit = {"overlaps": True, "claim": "c", "message": "m"}
    miss = {"overlaps": False, "claim": "c", "message": "m"}
    return {
        "configs": [a, b],
        "rows": [
            _row(a, "overclaim", hit=True, findings=[hit]),
            _row(a, "overclaim", hit=False, findings=[miss]),
            _row(a, "overclaim", status="failed", hit=None),
            _row(a, "hedged", findings=[hit]),
            _row(a, "hedged", findings=[miss]),
            _row(a, "hedged", findings=[]),
            _row(a, "control", findings=[miss]),
            _row(b, "overclaim", hit=True, findings=[hit]),
            _row(b, "hedged", status="error", findings=[hit]),
        ],
        "case_ids": [],
        "repeats": 1,
        "spent_usd": 0.0,
        "max_total_usd": 1.0,
        "stop_reason": "done",
    }


def test_critic_counts_only_ok_runs() -> None:
    ga, gb = critic_groups(_report(), "rep")
    assert ga.report == "rep" and ga.config == "vendor/model-a"
    assert [(c.key, c.count, c.n) for c in ga.counts] == [
        ("recall", 1, 2),
        ("hedged_fp", 1, 3),  # only the overlapping finding counts
        ("control", 1, 1),  # any finding counts
    ]
    assert ga.not_ok == 1
    assert gb.config == "other.md:vendor/model-b"
    assert [(c.count, c.n) for c in gb.counts] == [(1, 1), (0, 0), (0, 0)]
    assert gb.counts[1].rate is None and gb.counts[1].text == "no data"  # never 0 %
    assert ga.counts[0].text == "1/2" and ga.counts[0].rate == 0.5


def test_critic_rejects_bad_report() -> None:
    with pytest.raises(PlotDataError):
        critic_groups({"rows": []}, "rep")


def test_short_config() -> None:
    assert short_config("critic_overclaim.md:google/x-1") == "google/x-1"
    assert short_config("v2.md:google/x-1") == "v2.md:google/x-1"


def test_check_text_refuses_the_word() -> None:
    assert check_text("verdict accuracy") == "verdict accuracy"
    with pytest.raises(PlotDataError):
        check_text("Novelty eval")
