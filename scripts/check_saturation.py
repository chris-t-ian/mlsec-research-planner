"""Offline check of the literature saturation rule on stored run checkpoints (free: no network,
no LLM, no API key; analysis only, changes no setting).

    uv run python scripts/check_saturation.py --root <runs dir> [--root ...] \\
        [--benchmark benchmarks/novelty/dev.yaml] [--out report.md]

Today's rule (planner.saturation_min_new_papers): another round only if the last round added at
least that many new unique papers (merge_node counts them). Alternative: count only the new
papers that enter the top planner.judge_max_papers of the "score" judge ranking built from the
pool after that round, with thresholds 1 to 5.

Every *.checkpoints.sqlite under each --root is opened READ-ONLY (as replay_judge.py does);
only runs whose idea is in the given benchmark file (dev ideas) are used. For each pivot and
round r the pool is rebuilt from the findings of rounds <= r with the real merge_node and
build_judge_context (score ranking, no reranker). Output is deterministic Markdown (stdout or
--out); runs are sorted by path.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mlsec_planner.agent.planner.checkpoint import _make_serde
from mlsec_planner.agent.planner.deps import JudgeContextDeps, MergeDeps
from mlsec_planner.agent.planner.nodes import build_judge_context, merge_node
from mlsec_planner.benchmark.novelty import BenchmarkItem, load_benchmark
from mlsec_planner.config import PROJECT_ROOT, Settings
from mlsec_planner.contracts import MergedLiterature, ResearchPlan
from mlsec_planner.events import NullSink
from mlsec_planner.tools.sources.ids import normalize_paper_id

THRESHOLDS = (1, 2, 3, 4, 5)
BIG = 10_000  # judge_max_papers for the full ranking


def _fold(text: str) -> str:
    return " ".join(text.split())


def read_channel_values(path: Path) -> dict[str, Any] | str:
    """channel_values of the latest checkpoint, or the reason it cannot be read. The database
    is opened read-only and immutable: no -shm/-wal file is created, nothing is written."""
    from langgraph.checkpoint.sqlite import SqliteSaver

    wal = path.with_name(path.name + "-wal")
    if wal.is_file() and wal.stat().st_size > 0:
        return "WARNING: non-empty -wal file, an immutable read would be stale; skipped"
    uri = f"file:{path.resolve().as_posix()}?mode=ro&immutable=1"
    try:
        with closing(sqlite3.connect(uri, uri=True, check_same_thread=False)) as conn:
            saver = SqliteSaver(conn, serde=_make_serde())
            saver.is_setup = True  # never run setup(): it would write
            latest = next(iter(saver.list(None, limit=1)), None)
    except Exception as exc:
        return f"cannot read checkpoint ({type(exc).__name__})"
    if latest is None:
        return "no checkpoint"
    values = latest.checkpoint.get("channel_values")
    return values if isinstance(values, dict) else "no channel values"


@dataclass
class RoundRow:
    pivot: int
    round: int  # 1-based index among the pivot's rounds
    pool: int
    new_today: int
    new_top: int  # new papers inside the top judge_max_papers
    ranks: dict[str, int | None]  # normalized id -> 1-based rank (None = not in ranking)
    top_ids: frozenset[str]  # expected/neighbour ids inside the top


@dataclass
class RunResult:
    label: str
    idea_id: str
    rows: list[RoundRow] = field(default_factory=list)


def _ids(paper: Any) -> set[str]:
    return {normalize_paper_id(i) for i in (paper.paper_id, *paper.alt_ids)}


def analyse_run(
    values: dict[str, Any], item: BenchmarkItem, label: str, settings: Settings
) -> RunResult:
    cfg = settings.planner.model_copy(
        update={"judge_max_papers": BIG, "judge_paper_ranking": "score"}
    )
    top_n = settings.planner.judge_max_papers
    s = settings.model_copy(update={"planner": cfg})
    merge_deps, ctx_deps = (
        MergeDeps(settings=s, sink=NullSink()),
        JudgeContextDeps(settings=s, sink=NullSink()),
    )
    findings = list(values.get("findings", []))
    plans: list[ResearchPlan] = list(values.get("plans", []))
    targets = [normalize_paper_id(i) for i in (*item.expected_ids, *item.neighbor_ids)]
    result = RunResult(label=label, idea_id=item.id)
    for pivot in sorted({f.pivot for f in findings}):
        plan = next((p for p in reversed(plans) if p.pivot == pivot), None) or plans[-1].model_copy(
            update={"pivot": pivot}
        )
        rounds = sorted({f.round for f in findings if f.pivot == pivot})
        seen_before: set[str] = set()
        for k, r in enumerate(rounds, start=1):
            state: Any = {"plans": [plan], "findings": [f for f in findings if f.round <= r]}
            lit: MergedLiterature = merge_node(state, merge_deps)["literature"]
            state["literature"] = lit
            ranked = build_judge_context(state, ctx_deps)["judge_context"].papers
            new_ids = {p.paper_id for p in lit.papers if not seen_before.intersection(_ids(p))}
            for p in lit.papers:
                seen_before |= _ids(p)
            top = ranked[:top_n]
            ranks: dict[str, int | None] = {t: None for t in targets}
            for pos, p in enumerate(ranked, start=1):
                for t in targets:
                    if t in _ids(p) and ranks[t] is None:
                        ranks[t] = pos
            result.rows.append(
                RoundRow(
                    pivot=pivot,
                    round=k,
                    pool=len(lit.papers),
                    new_today=lit.new_papers_last_round,
                    new_top=sum(1 for p in top if p.paper_id in new_ids),
                    ranks=ranks,
                    top_ids=frozenset(
                        t for t, rk in ranks.items() if rk is not None and rk <= top_n
                    ),
                )
            )
    return result


def stop_round(
    rows: Sequence[RoundRow], *, alt: int | None, today_min: int, max_rounds: int
) -> tuple[int, str]:
    """(round, reason): first round whose rule says stop, else the last observed round."""
    for row in rows:
        count = row.new_today if alt is None else row.new_top
        if count < (today_min if alt is None else alt):
            return row.round, "saturated"
        if row.round >= max_rounds:
            return row.round, "max_rounds"
    return rows[-1].round, "run ended (not by this rule)"


def _by_pivot(result: RunResult) -> dict[int, list[RoundRow]]:
    out: dict[int, list[RoundRow]] = {}
    for row in result.rows:
        out.setdefault(row.pivot, []).append(row)
    return out


def _rank_cell(row: RoundRow, ids: Sequence[str], top_n: int) -> str:
    cells = []
    for i in ids:
        rk = row.ranks.get(normalize_paper_id(i))
        cells.append("-" if rk is None else f"{rk}{'*' if rk <= top_n else ''}")
    return " ".join(cells) or "n/a"


def render(
    results: list[RunResult],
    items: dict[str, BenchmarkItem],
    skipped: list[str],
    settings: Settings,
) -> str:
    p = settings.planner
    top_n, today_min, max_rounds = p.judge_max_papers, p.saturation_min_new_papers, p.max_lit_rounds
    lines = [
        "# Saturation rule offline check (generated by scripts/check_saturation.py)",
        "",
        f"Settings: saturation_min_new_papers={today_min}, judge_max_papers={top_n}, "
        f"max_lit_rounds={max_rounds}, ranking=score (no rerank). Runs analysed: {len(results)}; "
        f"skipped: {len(skipped)}.",
        "",
        "Rank columns: expected (E) and neighbour (N) papers, rank in the score ranking of the "
        "pool after that round; `*` = inside the top judge_max_papers, `-` = not in the pool.",
        "",
    ]
    for idea_id in sorted({r.idea_id for r in results}):
        item = items[idea_id]
        lines += [
            f"## {idea_id}",
            "",
            f"E = {', '.join(item.expected_ids)}; N = {', '.join(item.neighbor_ids) or 'none'}",
            "",
            "| run | pivot | round | pool | new (today) | new in top | E ranks | N ranks |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for res in sorted((r for r in results if r.idea_id == idea_id), key=lambda r: r.label):
            for row in res.rows:
                lines.append(
                    f"| {res.label} | {row.pivot} | {row.round} | {row.pool} | {row.new_today} "
                    f"| {row.new_top} | {_rank_cell(row, item.expected_ids, top_n)} "
                    f"| {_rank_cell(row, item.neighbor_ids, top_n)} |"
                )
        lines.append("")
    lines += summarize(results, settings)
    if skipped:
        lines += ["## Skipped", "", *[f"- {s}" for s in sorted(skipped)], ""]
    return "\n".join(lines)


RUN_ENDED = "run ended"


def summarize(results: list[RunResult], settings: Settings) -> list[str]:
    """Summary lines. Comparable pivots = those on which today's rule fired (saturated or
    max_lit_rounds reached) within the observed rounds; the others (e.g. runs stored under older
    settings that stopped after round 1 although today's rule says continue) are listed and
    excluded from every number."""
    p = settings.planner
    top_n, today_min, max_rounds = p.judge_max_papers, p.saturation_min_new_papers, p.max_lit_rounds
    all_pivots = [(r, rows) for r in results for rows in _by_pivot(r).values()]

    def today_stop(rows: Sequence[RoundRow]) -> tuple[int, str]:
        return stop_round(rows, alt=None, today_min=today_min, max_rounds=max_rounds)

    pivots = [(r, rows) for r, rows in all_pivots if not today_stop(rows)[1].startswith(RUN_ENDED)]
    excluded = [(r, rows) for r, rows in all_pivots if (r, rows) not in pivots]
    today = [today_stop(rows) for _, rows in pivots]
    total_rounds = sum(len(rows) for _, rows in pivots)
    later = [row for _, rows in pivots for row in rows if row.round >= 2]
    finals = [rows[-1].pool for _, rows in pivots]
    sat_any = sum(1 for _, rows in pivots if any(r.new_today < today_min for r in rows))
    sat_early = sum(1 for (k, why) in today if why == "saturated" and k < max_rounds)
    lines = [
        "## Summary",
        "",
        f"Comparable pivots: {len(pivots)} of {len(all_pivots)} (excluded: {len(excluded)}, "
        "listed below); every number in this section is over the comparable pivots only.",
        "",
        f"- Rounds observed: {total_rounds}; later rounds (round 2 and up): {len(later)}, of which "
        f"{sum(1 for r in later if r.new_top == 0)} add no paper to the top {top_n} and "
        f"{sum(1 for r in later if r.new_top <= 2)} add at most 2.",
        f"- Final pool size per pivot: {min(finals, default=0)} to {max(finals, default=0)} "
        "papers.",
        f"- Pivots with a round of fewer than {today_min} new papers: {sat_any}; pivots where "
        f"today's rule stopped before max_lit_rounds ({max_rounds}): {sat_early}.",
        "",
        "Rounds counted to the stop round of each rule. Saved = today's rounds minus the "
        "alternative's. Lost/gained = pivots where an expected/neighbour paper is in the top "
        f"{top_n} at today's stop round but not at the alternative's (lost), or the reverse "
        "(gained).",
        "",
        "| rule | rounds | saved vs today | pivots stopping by rule | lost | gained |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    details: list[str] = []
    today_rounds = sum(k for k, _ in today)
    lines.append(
        f"| today (all new >= {today_min}) | {today_rounds} | 0 | "
        f"{sum(1 for _, w in today if w == 'saturated')} | 0 | 0 |"
    )
    for t in THRESHOLDS:
        alts = [
            stop_round(rows, alt=t, today_min=today_min, max_rounds=max_rounds)
            for _, rows in pivots
        ]
        lost = gained = 0
        for (res, rows), (kt, _), (ka, _) in zip(pivots, today, alts, strict=True):
            at_today = rows[kt - 1].top_ids
            at_alt = rows[ka - 1].top_ids
            lost += bool(at_today - at_alt)
            gained += bool(at_alt - at_today)
            for what, ids in (("lost", at_today - at_alt), ("gained", at_alt - at_today)):
                if ids:
                    details.append(
                        f"- t={t}, {res.label} pivot {rows[0].pivot}: {what} "
                        f"{', '.join(sorted(ids))}"
                        f" (stop round {ka} instead of {kt})"
                    )
        lines.append(
            f"| top-{top_n} new >= {t} | {sum(k for k, _ in alts)} "
            f"| {today_rounds - sum(k for k, _ in alts)} "
            f"| {sum(1 for _, w in alts if w == 'saturated')} | {lost} | {gained} |"
        )
    lines.append("")
    if details:
        lines += ["Lost/gained detail:", "", *details, ""]
    if excluded:
        lines += [
            "Excluded pivots (observed rounds end before today's rule would stop; stored under "
            f"older settings, {max_rounds} rounds not reached and fewer than {today_min} new "
            "papers not seen):",
            "",
            *[f"- {r.label} pivot {rows[0].pivot}: {len(rows)} round(s)" for r, rows in excluded],
            "",
        ]
    return lines


def collect(
    roots: Sequence[Path], items: Sequence[BenchmarkItem], settings: Settings
) -> tuple[list[RunResult], list[str]]:
    by_idea = {_fold(i.idea): i for i in items}
    results: list[RunResult] = []
    skipped: list[str] = []
    for root in roots:
        for path in sorted(root.rglob("*.checkpoints.sqlite")):
            label = f"{path.parent.name}/{path.name.removesuffix('.checkpoints.sqlite')}"
            values = read_channel_values(path)
            if isinstance(values, str):
                skipped.append(f"{label}: {values}")
                continue
            item = by_idea.get(_fold(str(values.get("idea", ""))))
            if item is None:
                skipped.append(f"{label}: idea is not in the benchmark file")
            elif not values.get("findings") or not values.get("plans"):
                skipped.append(f"{label}: no findings or plan")
            else:
                results.append(analyse_run(values, item, label, settings))
    return results, skipped


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, action="append", required=True)
    ap.add_argument("--benchmark", type=Path, default=PROJECT_ROOT / "benchmarks/novelty/dev.yaml")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]  # never reads .env
    items = load_benchmark(args.benchmark)
    results, skipped = collect(args.root, items, settings)
    text = render(results, {i.id: i for i in items}, skipped, settings)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
