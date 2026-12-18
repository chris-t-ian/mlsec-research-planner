"""Static figures (SVG + PNG, 150 dpi) from stored eval outputs. Free and offline: no network,
no LLM call. Needs the `eval` dependency group (`uv sync --group eval`).

    uv run python scripts/plot_eval.py --run-dir runs/eval/<ts> [--out DIR]
    uv run python scripts/plot_eval.py --compare runs/eval/<a> runs/eval/<b> --labels before after
    uv run python scripts/plot_eval.py --critic runs/critic_o3/<report>.json [...] --out DIR

--run-dir: overall metrics with 95 % CI, per item x metric heatmap, cost per run.
--compare: overall metrics of two run dirs side by side (grouped bars with CIs).
--critic: recall, hedged false positives and control findings per replay report and config
(counts x/n of the ok runs, no CI), from the JSON written by scripts/replay_critic_o3.py.
Default output: <run-dir>/figures/ (with --run-dir), else --out is required.
Every value comes from the input files (data extraction: mlsec_planner.benchmark.plot_data);
a missing value is drawn as "no data", a point without CI is drawn without error bars.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.figure import Figure
from matplotlib.text import Text

from mlsec_planner.benchmark.plot_data import (
    CostData,
    CriticGroup,
    HeatmapData,
    MetricPoint,
    PlotDataError,
    check_text,
    compare_points,
    cost_data,
    critic_groups,
    overall_points,
    per_item_heatmap,
)

# Colour-blind-safe categorical slots 1-3 (validated all-pairs in the dataviz reference
# palette); each series also gets its own hatch so the figures read in black and white.
SERIES = ("#257de0", "#f47230", "#00b894")
HATCHES = ("", "//", "..")
INK = "#191919"
INK_2 = "#666666"
GRID = "#d9d9d9"
NO_DATA = "#efefef"
SEQUENTIAL = LinearSegmentedColormap.from_list(
    "seq_blue", ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]
)
DPI = 150

plt.rcParams.update(
    {
        "font.size": 9,
        "axes.edgecolor": INK_2,
        "axes.labelcolor": INK,
        "xtick.color": INK_2,
        "ytick.color": INK_2,
        "text.color": INK,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "svg.fonttype": "path",  # glyphs as paths: no font references in the SVG
        "hatch.color": INK,
        "hatch.linewidth": 0.6,
    }
)


class PlotInputError(Exception):
    """A missing or unreadable input file (friendly message, no traceback)."""


# --------------------------------------------------------------------------- helpers


def _pct(x: float) -> str:
    return f"{x:.0%}"


def _ci_text(p: MetricPoint, fmt: Any = _pct) -> str:
    if p.estimate is None:
        return "no data"
    if not p.has_ci:
        return f"{fmt(p.estimate)}, {p.note}"
    return f"{fmt(p.estimate)} [{fmt(p.low)}, {fmt(p.high)}]"


def _err(p: MetricPoint) -> list[list[float]] | None:
    if not p.has_ci:
        return None
    assert p.estimate is not None and p.low is not None and p.high is not None
    return [[max(p.estimate - p.low, 0.0)], [max(p.high - p.estimate, 0.0)]]


def _grid(ax: Any, axis: str) -> None:
    ax.grid(axis=axis, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def save(fig: Figure, out: Path, stem: str) -> list[Path]:
    """Check every text of the figure, then write <stem>.svg and <stem>.png."""
    for t in fig.findobj(Text):
        check_text(t.get_text())
    out.mkdir(parents=True, exist_ok=True)
    paths = [out / f"{stem}.svg", out / f"{stem}.png"]
    fig.savefig(paths[0], format="svg", metadata={"Date": None}, bbox_inches="tight")
    fig.savefig(paths[1], format="png", dpi=DPI, bbox_inches="tight")
    plt.close(fig)
    return paths


# --------------------------------------------------------------------------- figures


def plot_overall(points: Sequence[MetricPoint], run_label: str, out: Path) -> list[Path]:
    """Figure 1: overall rates, dot and 95 % CI whisker; counts in the labels."""
    fig, ax = plt.subplots(figsize=(7.5, 0.7 * len(points) + 1.4))
    ys = np.arange(len(points))[::-1]
    for y, p in zip(ys, points, strict=True):
        if p.estimate is not None:
            ax.errorbar(
                p.estimate,
                y,
                xerr=_err(p),
                fmt="o",
                color=SERIES[0],
                ecolor=SERIES[0],
                markersize=8,
                capsize=4,
                elinewidth=2,
            )
        x_text = p.high if p.has_ci and p.high is not None else (p.estimate or 0.0)
        ax.text(
            min(x_text + 0.03, 1.08),
            y,
            _ci_text(p),
            va="center",
            ha="left",
            color=INK if p.estimate is not None else INK_2,
        )
    ax.set_yticks(ys, [f"{p.label}\n({p.counts})" for p in points])
    ax.set_xlim(0, 1.45)
    ax.set_xticks(np.linspace(0, 1, 6), [_pct(x) for x in np.linspace(0, 1, 6)])
    ax.set_ylim(-0.6, len(points) - 0.4)
    _grid(ax, "x")
    ax.spines["bottom"].set_bounds(0, 1)
    ax.set_title(
        f"Planner eval {run_label}: overall metrics (95 % cluster-bootstrap CI)", loc="left"
    )
    return save(fig, out, "overall_metrics")


def plot_heatmap(data: HeatmapData, run_label: str, out: Path) -> list[Path]:
    """Figure 2: per item x metric means with values (and n) in the cells; no data hatched."""
    n_i, n_m = len(data.items), len(data.metrics)
    fig, ax = plt.subplots(figsize=(1.6 * n_m + 1.8, 0.55 * n_i + 1.6))
    arr = np.array([[np.nan if v is None else v for v in row] for row in data.values], float)
    ax.imshow(np.ma.masked_invalid(arr), cmap=SEQUENTIAL, vmin=0, vmax=1, aspect="auto")
    for i in range(n_i):
        for j in range(n_m):
            v, n = data.values[i][j], data.ns[i][j]
            if v is None:
                ax.add_patch(
                    plt.Rectangle(
                        (j - 0.5, i - 0.5), 1, 1, facecolor=NO_DATA, hatch="//", edgecolor=GRID
                    )
                )
                ax.text(
                    j,
                    i,
                    "no data",
                    ha="center",
                    va="center",
                    color=INK,
                    bbox={"facecolor": "white", "edgecolor": "none", "pad": 2},
                )
                continue
            dark = v >= 0.55
            ax.text(
                j,
                i,
                f"{_pct(v)}\n(n={n})",
                ha="center",
                va="center",
                color="white" if dark else INK,
                fontsize=8.5,
            )
    ax.set_xticks(range(n_m), [lbl.replace(" ", "\n", 1) for lbl in data.labels])
    ax.set_yticks(range(n_i), data.items)
    ax.tick_params(length=0)
    ax.xaxis.tick_top()
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_xticks(np.arange(-0.5, n_m, 1), minor=True)
    ax.set_yticks(np.arange(-0.5, n_i, 1), minor=True)
    ax.grid(which="minor", color="white", linewidth=2)
    ax.tick_params(which="minor", length=0)
    ax.set_title(
        f"Planner eval {run_label}: per item mean over runs (n = runs in the population)",
        loc="left",
        pad=34,
    )
    return save(fig, out, "per_item_heatmap")


def plot_cost(data: CostData, run_label: str, out: Path) -> list[Path]:
    """Figure 3: every run's cost per item (strip) and the overall mean with its 95 % CI."""
    fig, ax = plt.subplots(figsize=(max(5.0, 1.0 * len(data.items) + 2.5), 3.8))
    m = data.mean
    if m.estimate is not None:
        if m.has_ci:
            ax.axhspan(m.low, m.high, color=SERIES[0], alpha=0.12, linewidth=0)  # type: ignore[arg-type]
        ax.axhline(m.estimate, color=SERIES[0], linewidth=2)
    for x, costs in enumerate(data.costs):
        offsets = np.linspace(-0.12, 0.12, len(costs)) if len(costs) > 1 else np.zeros(1)
        ax.plot(
            x + offsets,
            costs,
            "o",
            color=INK,
            markerfacecolor="white",
            markersize=7,
            markeredgewidth=1.4,
        )
    ax.set_xticks(range(len(data.items)), data.items)
    ax.set_xlim(-0.6, len(data.items) - 0.4)
    ax.set_ylim(bottom=0)
    ax.set_ylabel("cost per run (USD)")
    _grid(ax, "y")
    n_runs = sum(len(c) for c in data.costs)
    mean_text = _ci_text(m, lambda v: f"${v:.4f}")
    ax.set_title(
        f"Planner eval {run_label}: cost per run ({n_runs} ok runs)\n"
        f"line and band: mean {mean_text} ({m.counts}), 95 % cluster-bootstrap CI",
        loc="left",
    )
    return save(fig, out, "cost_per_run")


def plot_compare(
    summaries: Sequence[dict[str, Any]], labels: Sequence[str], out: Path
) -> list[Path]:
    """Figure 4: overall rates of two run dirs, grouped bars with 95 % CI."""
    pairs = compare_points(summaries[0], summaries[1])
    fig, ax = plt.subplots(figsize=(10.0, 4.6))
    width = 0.36
    xs = np.arange(len(pairs))
    notes: list[str] = []
    for k, label in enumerate(labels):
        pts = [p.a if k == 0 else p.b for p in pairs]
        pos = xs + (k - 0.5) * width
        legend_label: str | None = label
        for x, p in zip(pos, pts, strict=True):
            if p.estimate is None:
                ax.text(x, 0.02, "no data", ha="center", va="bottom", rotation=90, color=INK_2)
                continue
            ax.bar(
                x,
                p.estimate,
                width * 0.94,
                yerr=_err(p),
                color=SERIES[k],
                hatch=HATCHES[k],
                edgecolor="white",
                linewidth=0.8,
                capsize=3,
                error_kw={"ecolor": INK, "elinewidth": 1.2},
                label=legend_label,
            )
            legend_label = None
            top = p.high if p.has_ci and p.high is not None else p.estimate
            ax.text(x, top + 0.02, _pct(p.estimate), ha="center", va="bottom", fontsize=8)
            if p.note:
                notes.append(f"{label} / {p.label}: {p.note}")
    ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(1.0, 1.0))
    ticks = [
        f"{p.label}\n({p.a.counts})"
        if p.a.counts == p.b.counts
        else f"{p.label}\n{labels[0]}: {p.a.counts}\n{labels[1]}: {p.b.counts}"
        for p in pairs
    ]
    ax.set_xticks(xs, ticks, fontsize=8)
    ax.set_ylim(0, 1.15)
    ax.set_yticks(np.linspace(0, 1, 6), [_pct(y) for y in np.linspace(0, 1, 6)])
    ax.spines["left"].set_bounds(0, 1)
    _grid(ax, "y")
    title = f"Planner eval: {labels[0]} vs {labels[1]} (95 % cluster-bootstrap CI)"
    if notes:
        title += "\nwithout error bars: " + "; ".join(notes)
    ax.set_title(title, loc="left")
    return save(fig, out, "compare")


def plot_critic(groups: Sequence[CriticGroup], out: Path) -> list[Path]:
    """Figure 5: per report and config, recall / hedged FP / control as x/n of ok runs."""
    n_m = len(groups[0].counts)
    fig, ax = plt.subplots(figsize=(8.5, 0.95 * len(groups) + 1.6))
    bar = 0.26
    ys = np.arange(len(groups))[::-1].astype(float)
    labelled: set[str] = set()
    for g_y, g in zip(ys, groups, strict=True):
        for k, c in enumerate(g.counts):
            y = g_y + (1 - k) * bar
            if c.rate is not None:
                ax.barh(
                    y,
                    c.rate,
                    bar * 0.92,
                    color=SERIES[k],
                    hatch=HATCHES[k],
                    edgecolor="white",
                    linewidth=0.8,
                    label=c.label if c.key not in labelled else None,
                )
                labelled.add(c.key)
            ax.text(
                (c.rate or 0.0) + 0.01,
                y,
                c.text,
                va="center",
                ha="left",
                fontsize=8,
                color=INK if c.rate is not None else INK_2,
            )
    ylabels = [
        f"{g.report}\n{g.config}"
        + (
            f"\n({g.not_ok} run{'' if g.not_ok == 1 else 's'} not ok, not counted)"
            if g.not_ok
            else ""
        )
        for g in groups
    ]
    ax.set_yticks(ys, ylabels, fontsize=7.5)
    ax.set_xlim(0, 1.12)
    ax.set_xticks(np.linspace(0, 1, 6), [_pct(x) for x in np.linspace(0, 1, 6)])
    ax.spines["bottom"].set_bounds(0, 1)
    _grid(ax, "x")
    ax.legend(frameon=False, loc="lower left", bbox_to_anchor=(0.0, 1.0), ncol=n_m)
    ax.set_title(
        "Critic O3 replay on planted overclaims: share of ok runs (x/n), no CI",
        loc="left",
        pad=24,
    )
    return save(fig, out, "critic_o3")


# --------------------------------------------------------------------------- CLI


def load_json(path: Path, what: str) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise PlotInputError(f"{what}: cannot read {path}") from None
    except json.JSONDecodeError:
        raise PlotInputError(f"{what}: {path} is not valid JSON") from None
    if not isinstance(data, dict):
        raise PlotInputError(f"{what}: {path} is not a JSON object")
    return data


def load_summary(run_dir: Path) -> dict[str, Any]:
    return load_json(run_dir / "summary.json", f"run dir {run_dir}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-dir", type=Path, help="eval run dir with summary.json")
    parser.add_argument("--compare", type=Path, nargs=2, metavar=("DIR_A", "DIR_B"))
    parser.add_argument("--labels", nargs=2, metavar=("A", "B"), help="names for --compare")
    parser.add_argument(
        "--critic", type=Path, nargs="+", metavar="FILE", help="replay_critic_o3 JSON report(s)"
    )
    parser.add_argument("--out", type=Path, help="output dir (default <run-dir>/figures)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not (args.run_dir or args.compare or args.critic):
        parser.error("give --run-dir, --compare and/or --critic")
    if args.labels and not args.compare:
        parser.error("--labels needs --compare")
    if args.out is None and args.run_dir is None:
        parser.error("--out is required without --run-dir")
    out: Path = args.out or args.run_dir / "figures"
    written: list[Path] = []
    try:
        if args.run_dir:
            summary = load_summary(args.run_dir)
            label = check_text(args.run_dir.name)
            written += plot_overall(overall_points(summary), label, out)
            written += plot_heatmap(per_item_heatmap(summary), label, out)
            written += plot_cost(cost_data(summary), label, out)
        if args.compare:
            labels = args.labels or [d.name for d in args.compare]
            for lbl in labels:
                check_text(lbl)
            if labels[0] == labels[1]:
                raise PlotInputError("--labels must differ")
            written += plot_compare([load_summary(d) for d in args.compare], labels, out)
        if args.critic:
            groups: list[CriticGroup] = []
            for f in args.critic:
                groups += critic_groups(load_json(f, "critic report"), check_text(f.stem))
            if not groups:
                raise PlotInputError("critic report(s): no configs")
            written += plot_critic(groups, out)
    except (PlotInputError, PlotDataError) as exc:
        print(f"Plotting failed: {exc}", file=sys.stderr)
        return 2
    for p in written:
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
