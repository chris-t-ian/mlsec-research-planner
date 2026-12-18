"""Data extraction for the eval figures (scripts/plot_eval.py).

Pure functions, no I/O and no matplotlib. Inputs are the parsed `summary.json` of
`scripts/run_eval.py` and the parsed JSON report of `scripts/replay_critic_o3.py`. Every value
comes from the input; a missing value stays None ("no data") and is never filled in.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

# Rate metrics of the novelty eval (keys of summary.json "overall" / "per_item"), in plot order.
RATE_METRICS: dict[str, str] = {
    "verdict_accuracy": "verdict accuracy",
    "expected_retrieval": "expected-paper retrieval",
    "citation": "expected-paper citation",
    "design_reached": "design reached",
}
COST_METRIC = "mean_cost_usd"
COST_LABEL = "cost per run (USD)"

# Critic O3 replay measures (as in replay_critic_o3.render_markdown), in plot order.
CRITIC_MEASURES: dict[str, str] = {
    "recall": "recall (overclaim variants)",
    "hedged_fp": "hedged false positives",
    "control": "control runs with findings",
}

_FORBIDDEN = re.compile(r"novel", re.IGNORECASE)


class PlotDataError(ValueError):
    """The input does not have the shape the figures need."""


def check_text(text: str) -> str:
    """Return `text` unchanged; refuse any figure text containing the word "novel" (project
    rule: never claim it, not even in a title)."""
    if _FORBIDDEN.search(text):
        raise PlotDataError(f"figure text must not contain 'novel': {text!r}")
    return text


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


# --------------------------------------------------------------------------- eval summary


class MetricPoint(BaseModel):
    """One overall metric of a summary (estimate with its 95 % cluster-bootstrap CI)."""

    key: str
    label: str
    estimate: float | None  # None: no runs in the population
    low: float | None  # None: no CI (fewer than 2 items)
    high: float | None
    n_items: int
    n_runs: int

    @property
    def has_ci(self) -> bool:
        return self.estimate is not None and self.low is not None and self.high is not None

    @property
    def counts(self) -> str:
        return f"{_plural(self.n_items, 'item')} / {_plural(self.n_runs, 'run')}"

    @property
    def note(self) -> str | None:
        """Why a point is drawn without error bars, or None if it has a CI."""
        if self.estimate is None:
            return "no data"
        if not self.has_ci:
            return f"no CI ({_plural(self.n_items, 'item')})"
        return None


def _mapping(value: Any, what: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise PlotDataError(f"{what}: expected a mapping")
    return value


def _opt_float(value: Any, what: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise PlotDataError(f"{what}: expected a number or null")
    return float(value)


def _int(value: Any, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise PlotDataError(f"{what}: expected a non-negative integer")
    return value


def metric_point(summary: Mapping[str, Any], key: str, label: str) -> MetricPoint:
    """The overall value of `key`. A metric missing from the summary is a point without data
    (n 0), never a zero."""
    overall = _mapping(summary.get("overall"), "summary.overall")
    raw = overall.get(key)
    if raw is None:
        return MetricPoint(
            key=key, label=label, estimate=None, low=None, high=None, n_items=0, n_runs=0
        )
    raw = _mapping(raw, f"overall.{key}")
    point = MetricPoint(
        key=key,
        label=label,
        estimate=_opt_float(raw.get("estimate"), f"overall.{key}.estimate"),
        low=_opt_float(raw.get("low"), f"overall.{key}.low"),
        high=_opt_float(raw.get("high"), f"overall.{key}.high"),
        n_items=_int(raw.get("n_items", 0), f"overall.{key}.n_items"),
        n_runs=_int(raw.get("n_runs", 0), f"overall.{key}.n_runs"),
    )
    if point.has_ci:
        assert point.low is not None and point.high is not None and point.estimate is not None
        if not point.low <= point.high:
            raise PlotDataError(f"overall.{key}: low > high")
    return point


def overall_points(
    summary: Mapping[str, Any], metrics: Mapping[str, str] = RATE_METRICS
) -> list[MetricPoint]:
    """Figure 1: the overall rate metrics in plot order."""
    return [metric_point(summary, key, label) for key, label in metrics.items()]


class HeatmapData(BaseModel):
    """Figure 2: items (rows) x metrics (columns). values[i][j] is the per-item mean or None
    (no runs in that metric's population, e.g. an item without expected papers); ns[i][j] is
    the number of runs behind it."""

    items: list[str]
    metrics: list[str]
    labels: list[str]
    values: list[list[float | None]]
    ns: list[list[int]]


def per_item_heatmap(
    summary: Mapping[str, Any], metrics: Mapping[str, str] = RATE_METRICS
) -> HeatmapData:
    per_item = _mapping(summary.get("per_item"), "summary.per_item")
    if not per_item:
        raise PlotDataError("summary.per_item is empty")
    values: list[list[float | None]] = []
    ns: list[list[int]] = []
    for item_id, row in per_item.items():
        row = _mapping(row, f"per_item.{item_id}")
        vals: list[float | None] = []
        counts: list[int] = []
        for key in metrics:
            cell = row.get(key)
            if cell is None:
                vals.append(None)
                counts.append(0)
                continue
            cell = _mapping(cell, f"per_item.{item_id}.{key}")
            n = _int(cell.get("n", 0), f"per_item.{item_id}.{key}.n")
            mean = _opt_float(cell.get("mean"), f"per_item.{item_id}.{key}.mean")
            vals.append(mean if n > 0 else None)
            counts.append(n)
        values.append(vals)
        ns.append(counts)
    return HeatmapData(
        items=[str(k) for k in per_item],
        metrics=list(metrics),
        labels=list(metrics.values()),
        values=values,
        ns=ns,
    )


class CostData(BaseModel):
    """Figure 3: the cost of every run in the mean-cost population (outcome "ok"), per item,
    plus the overall mean with its CI from the summary."""

    items: list[str]
    costs: list[list[float]]  # parallel to items
    mean: MetricPoint


def cost_data(summary: Mapping[str, Any]) -> CostData:
    """Per-run costs from summary["runs"] (the stored EvalRecords), outcome "ok" only: the
    same population as run_eval.py's mean_cost_usd. The mean and its CI are taken from
    summary.overall, not recomputed."""
    runs = summary.get("runs")
    if not isinstance(runs, Sequence) or isinstance(runs, str):
        raise PlotDataError("summary.runs: expected a list of run records")
    by_item: dict[str, list[float]] = {}
    for i, rec in enumerate(runs):
        rec = _mapping(rec, f"runs[{i}]")
        if rec.get("outcome") != "ok":
            continue
        cost = _opt_float(rec.get("cost_usd"), f"runs[{i}].cost_usd")
        if cost is None:
            raise PlotDataError(f"runs[{i}].cost_usd is missing")
        by_item.setdefault(str(rec.get("item_id")), []).append(cost)
    return CostData(
        items=list(by_item),
        costs=list(by_item.values()),
        mean=metric_point(summary, COST_METRIC, COST_LABEL),
    )


class ComparePair(BaseModel):
    """Figure 4: one metric in run A and run B."""

    key: str
    label: str
    a: MetricPoint
    b: MetricPoint


def compare_points(
    summary_a: Mapping[str, Any],
    summary_b: Mapping[str, Any],
    metrics: Mapping[str, str] = RATE_METRICS,
) -> list[ComparePair]:
    return [
        ComparePair(
            key=key,
            label=label,
            a=metric_point(summary_a, key, label),
            b=metric_point(summary_b, key, label),
        )
        for key, label in metrics.items()
    ]


# --------------------------------------------------------------------------- critic replay


class _FindingIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    overlaps: bool


class _RowIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    config: str
    variant: str
    status: str
    findings: list[_FindingIn] = []
    hit: bool | None = None


class _ReportIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    rows: list[_RowIn]
    configs: list[str]


class CriticCount(BaseModel):
    """x of n ok runs. n 0 means no data (rate None), never 0 %."""

    key: str
    label: str
    count: int
    n: int

    @property
    def rate(self) -> float | None:
        return self.count / self.n if self.n else None

    @property
    def text(self) -> str:
        return f"{self.count}/{self.n}" if self.n else "no data"


class CriticGroup(BaseModel):
    """One config of one replay report: recall, hedged false positives, control (counts, no
    CI by ruling), plus the runs that were not ok and so not counted."""

    report: str
    config: str
    counts: list[CriticCount]
    not_ok: int


def short_config(label: str) -> str:
    """'critic_overclaim.md:google/model-x' -> 'google/model-x' (the shipped prompt name adds
    nothing); any other prompt name stays in the label."""
    prompt, sep, model = label.partition(":")
    return model if sep and prompt == "critic_overclaim.md" else label


def critic_groups(report: Mapping[str, Any], report_label: str) -> list[CriticGroup]:
    """Counts exactly as replay_critic_o3.render_markdown: only status "ok" runs count;
    recall = overclaim runs with a hit; hedged FP = hedged runs with a finding that overlaps
    the appended sentence; control = control runs with any finding."""
    try:
        parsed = _ReportIn.model_validate(report)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or '<root>'}: {e['type']}"
            for e in exc.errors(include_input=False, include_url=False)
        )
        raise PlotDataError(f"critic report: {problems}") from None
    groups = []
    for config in parsed.configs:
        mine = [r for r in parsed.rows if r.config == config]

        def ok(variant: str, rows: list[_RowIn] = mine) -> list[_RowIn]:
            return [r for r in rows if r.variant == variant and r.status == "ok"]

        over, hedged, control = ok("overclaim"), ok("hedged"), ok("control")
        values = {
            "recall": (sum(bool(r.hit) for r in over), len(over)),
            "hedged_fp": (sum(any(f.overlaps for f in r.findings) for r in hedged), len(hedged)),
            "control": (sum(bool(r.findings) for r in control), len(control)),
        }
        groups.append(
            CriticGroup(
                report=report_label,
                config=short_config(config),
                counts=[
                    CriticCount(key=k, label=label, count=values[k][0], n=values[k][1])
                    for k, label in CRITIC_MEASURES.items()
                ],
                not_ok=sum(r.status != "ok" for r in mine),
            )
        )
    return groups
