"""Breakdown of a stored eval summary as Markdown. Free and offline: no network, no LLM call.

    uv run python scripts/eval_breakdown.py --summary docs/results/test-20261218-173221/summary.json

Reads the `runs` list of a summary.json written by scripts/run_eval.py. Runs with
judge_failed true or without a verdict are excluded and counted separately; every metric
below is computed over the remaining runs ("runs with a verdict"):

a) confusion matrix expected_verdict (rows) x verdict (columns), recall per row
b) exact match: verdict == expected_verdict
c) combined pass: acceptable and (expected_cited non-empty or expected_ids empty)
d) combined pass, only runs with non-empty expected_ids
e) constant baseline: items whose acceptable_verdicts contain "partially_done"
f) consistency: items with more than one distinct verdict across repeats
g) funnel over runs with non-empty expected_ids: runs with a non-empty
   expected_in_literature, expected_in_context, expected_cited
h) critic: count of each status per check in critic_checks; distribution of revisions
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

Run = dict[str, Any]

VERDICT_ORDER = ("already_done", "partially_done", "no_prior_work_found")
BASELINE_VERDICT = "partially_done"
FUNNEL_STAGES = ("expected_in_literature", "expected_in_context", "expected_cited")


def split_runs(runs: Sequence[Run]) -> tuple[list[Run], list[Run]]:
    """(runs with a verdict, excluded runs: judge_failed true or no verdict)."""
    kept: list[Run] = []
    excluded: list[Run] = []
    for run in runs:
        if run.get("judge_failed") or not run.get("verdict"):
            excluded.append(run)
        else:
            kept.append(run)
    return kept, excluded


def verdict_labels(runs: Sequence[Run]) -> list[str]:
    seen = {r["verdict"] for r in runs} | {r["expected_verdict"] for r in runs}
    return [v for v in VERDICT_ORDER if v in seen] + sorted(seen - set(VERDICT_ORDER))


def confusion(runs: Sequence[Run]) -> dict[str, Counter[str]]:
    matrix: dict[str, Counter[str]] = defaultdict(Counter)
    for run in runs:
        matrix[run["expected_verdict"]][run["verdict"]] += 1
    return matrix


def exact_match(runs: Sequence[Run]) -> tuple[int, int]:
    return sum(r["verdict"] == r["expected_verdict"] for r in runs), len(runs)


def combined_pass(run: Run) -> bool:
    return bool(run["acceptable"]) and (bool(run["expected_cited"]) or not run["expected_ids"])


def combined(runs: Sequence[Run]) -> tuple[int, int]:
    return sum(combined_pass(r) for r in runs), len(runs)


def with_expected(runs: Sequence[Run]) -> list[Run]:
    return [r for r in runs if r["expected_ids"]]


def by_item(runs: Sequence[Run]) -> dict[str, list[Run]]:
    items: dict[str, list[Run]] = defaultdict(list)
    for run in runs:
        items[run["item_id"]].append(run)
    return dict(items)


def constant_baseline(runs: Sequence[Run], verdict: str = BASELINE_VERDICT) -> tuple[int, int]:
    items = by_item(runs)
    hits = sum(any(verdict in r["acceptable_verdicts"] for r in rs) for rs in items.values())
    return hits, len(items)


def inconsistent_items(runs: Sequence[Run]) -> tuple[list[str], int]:
    items = by_item(runs)
    unstable = sorted(i for i, rs in items.items() if len({r["verdict"] for r in rs}) > 1)
    return unstable, len(items)


def funnel(runs: Sequence[Run]) -> tuple[list[tuple[str, int]], int]:
    subset = with_expected(runs)
    return [(stage, sum(bool(r[stage]) for r in subset)) for stage in FUNNEL_STAGES], len(subset)


def critic_statuses(runs: Sequence[Run]) -> dict[str, Counter[str]]:
    checks: dict[str, Counter[str]] = defaultdict(Counter)
    for run in runs:
        for check, status in (run.get("critic_checks") or {}).items():
            checks[check][status] += 1
    return dict(checks)


def revisions(runs: Sequence[Run]) -> Counter[int]:
    return Counter(int(r.get("revisions") or 0) for r in runs)


def _frac(k: int, n: int) -> str:
    pct = f" ({100 * k / n:.1f} %)" if n else ""
    return f"{k} of {n}{pct}"


def render(summary: dict[str, Any]) -> str:
    runs: list[Run] = list(summary.get("runs") or [])
    kept, excluded = split_runs(runs)
    out: list[str] = ["# Eval breakdown", ""]
    out.append(
        f"Runs: {len(runs)}; with a verdict: {len(kept)}; excluded (judge failed or no "
        f"verdict): {len(excluded)}"
        + (
            " (" + ", ".join(f"{r['item_id']} r{r['repeat']}" for r in excluded) + ")"
            if excluded
            else ""
        )
        + ". All metrics below are over runs with a verdict."
    )
    out.append("")

    labels = verdict_labels(kept)
    matrix = confusion(kept)
    out += ["## a) Confusion matrix (rows: expected, columns: verdict)", ""]
    out.append("| expected \\ verdict | " + " | ".join(labels) + " | recall |")
    out.append("|---" * (len(labels) + 2) + "|")
    for row in labels:
        if row not in matrix:
            continue
        counts = matrix[row]
        total = sum(counts.values())
        cells = " | ".join(str(counts.get(col, 0)) for col in labels)
        out.append(f"| {row} | {cells} | {_frac(counts.get(row, 0), total)} |")
    out.append("")

    out += ["## b) to g)", ""]
    out.append(f"- b) exact match (verdict == expected_verdict): {_frac(*exact_match(kept))}")
    out.append(
        "- c) combined pass (acceptable and expected paper cited, or no expected paper): "
        f"{_frac(*combined(kept))}"
    )
    out.append(
        f"- d) combined pass, runs with an expected paper: {_frac(*combined(with_expected(kept)))}"
    )
    out.append(
        f'- e) constant "{BASELINE_VERDICT}" baseline, items where it is acceptable: '
        f"{_frac(*constant_baseline(kept))}"
    )
    unstable, n_items = inconsistent_items(kept)
    out.append(
        f"- f) items with more than one distinct verdict across repeats: "
        f"{_frac(len(unstable), n_items)}" + (f" ({', '.join(unstable)})" if unstable else "")
    )
    stages, n_exp = funnel(kept)
    out.append(
        "- g) funnel, runs with an expected paper (at least one expected paper at the stage): "
        + ", ".join(f"{stage} {_frac(k, n_exp)}" for stage, k in stages)
    )
    out.append("")

    out += ["## h) Critic", ""]
    checks = critic_statuses(kept)
    statuses = sorted({s for c in checks.values() for s in c})
    out.append("| check | " + " | ".join(statuses) + " | runs |")
    out.append("|---" * (len(statuses) + 2) + "|")
    for check, counts in checks.items():
        cells = " | ".join(str(counts.get(s, 0)) for s in statuses)
        out.append(f"| {check} | {cells} | {sum(counts.values())} |")
    out.append("")
    rev = revisions(kept)
    out.append(
        "Revisions per run: "
        + ", ".join(f"{k}: {_frac(v, len(kept))}" for k, v in sorted(rev.items()))
    )
    return "\n".join(out) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--summary", type=Path, required=True, help="path to summary.json")
    args = parser.parse_args(argv)
    try:
        summary = json.loads(args.summary.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"Cannot read {args.summary}: {exc}\n")
        return 1
    sys.stdout.write(render(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
