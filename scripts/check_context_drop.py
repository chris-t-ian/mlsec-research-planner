"""Offline check: where is an expected paper dropped before the judge (free: no network, no LLM,
no API key; analysis only, changes no setting).

    uv run python scripts/check_context_drop.py --root <runs dir> [--root ...] \\
        [--idea dev-05] [--benchmark benchmarks/novelty/dev.yaml] [--scorer none|local] \\
        [--out report.md]

For every stored run of the idea the script reads the merged literature of the final checkpoint
and reports, for each expected (any_of) and neighbour paper: is it in the pool, with which
passages (source, kind, score), is it in the local KB (PaperRef.in_local_kb), its rank among the
papers build_judge_context can choose from (papers with at least one passage; "score" ranking,
the planner.judge_paper_ranking setting of the run), how many papers have a score at all, the
smallest judge_max_papers that would keep it, and whether it is in the stored judge context.
Counterfactuals (no setting is changed, the real build_judge_context is replayed): paper cut 15,
20, 25, 30, and N slots of the judge context reserved for the best unscored papers (retrieval
order). With --scorer local also the rank under judge_paper_ranking "rerank" (local
cross-encoder from the local HF cache; slow, CPU).

Checkpoints are opened read-only and immutable (reader of check_saturation.py). Output is
deterministic Markdown (stdout or --out); runs are sorted by path.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_dev01_retrieval import local_scorer
from check_saturation import _fold, _ids, read_channel_values

from mlsec_planner.agent.planner import external_rank
from mlsec_planner.agent.planner.deps import JudgeContextDeps
from mlsec_planner.agent.planner.nodes import build_judge_context
from mlsec_planner.agent.planner.passage_scorer import PassageScorer
from mlsec_planner.benchmark.novelty import BenchmarkItem, load_benchmark
from mlsec_planner.config import PROJECT_ROOT, Settings
from mlsec_planner.contracts import JudgeContext, MergedLiterature, PaperRef, Passage
from mlsec_planner.events import NullSink
from mlsec_planner.tools.sources.ids import normalize_paper_id

BIG = 10_000
PAPER_CUTS = (15, 20, 25, 30)
RESERVE = (1, 2, 3, 5)


def _context(
    lit: MergedLiterature,
    settings: Settings,
    *,
    papers: int,
    ranking: str = "score",
    plans: list[Any] | None = None,
    scorer: PassageScorer | None = None,
) -> JudgeContext:
    cfg = settings.planner.model_copy(
        update={"judge_max_papers": papers, "judge_paper_ranking": ranking}
    )
    deps = JudgeContextDeps(
        settings=settings.model_copy(update={"planner": cfg}), sink=NullSink(), scorer=scorer
    )
    state: Any = {"literature": lit, "plans": plans or []}
    return build_judge_context(state, deps)["judge_context"]


def _best(passages: list[Passage]) -> float | None:
    scores = [x.score for x in passages if x.score is not None]
    return max(scores) if scores else None


@dataclass
class PaperRow:
    target: str
    role: str  # E (expected, any_of) or N (neighbour)
    in_pool: bool
    in_local_kb: bool | None
    passages: list[str] = field(default_factory=list)  # "id kind source score chars"
    scored: bool = False
    rank: int | None = None  # 1-based among the candidates in the run's ranking
    rank_rerank: int | None = None
    need_papers: int | None = None  # smallest judge_max_papers that keeps the paper
    in_stored_context: bool = False
    kept_at: dict[int, bool] = field(default_factory=dict)  # paper cut -> in context
    reserve_needed: int | None = None  # smallest reserved unscored slots that keep it


@dataclass
class RunRow:
    label: str
    pool_papers: int
    candidates: int  # papers with at least one passage
    scored_papers: int
    unscored_papers: int
    papers_without_passage: int
    stored_papers: int
    stored_matches_rebuild: bool
    ranking: str
    papers: list[PaperRow] = field(default_factory=list)


def _reserve_ids(lit: MergedLiterature, top: int, reserve: int) -> set[str]:
    """Paper ids kept when `reserve` of the `top` slots go to the best unscored papers (retrieval
    order) and the rest to the best scored papers (the same sort as build_judge_context)."""
    by_paper: dict[str, list[Passage]] = {}
    for x in lit.passages:
        by_paper.setdefault(x.paper_id, []).append(x)
    pos = {p.paper_id: i for i, p in enumerate(lit.papers)}
    cands = [p for p in lit.papers if p.paper_id in by_paper]
    scored = sorted(
        (p for p in cands if _best(by_paper[p.paper_id]) is not None),
        key=lambda p: (-(_best(by_paper[p.paper_id]) or 0.0), pos[p.paper_id]),
    )
    unscored = [p for p in cands if _best(by_paper[p.paper_id]) is None]
    keep_unscored = unscored[:reserve]
    keep_scored = scored[: max(top - len(keep_unscored), 0)]
    return {p.paper_id for p in (*keep_scored, *keep_unscored)}


def analyse_run(
    values: dict[str, Any],
    item: BenchmarkItem,
    label: str,
    settings: Settings,
    scorer: PassageScorer | None = None,
) -> RunRow:
    lit: MergedLiterature = values["literature"]
    stored: JudgeContext | None = values.get("judge_context")
    plans = list(values.get("plans", []))
    top = settings.planner.judge_max_papers
    by_paper: dict[str, list[Passage]] = {}
    for x in lit.passages:
        by_paper.setdefault(x.paper_id, []).append(x)
    cands = [p for p in lit.papers if p.paper_id in by_paper]
    scored_n = sum(1 for p in cands if _best(by_paper[p.paper_id]) is not None)
    full = _context(lit, settings, papers=BIG, plans=plans)
    rank = {p.paper_id: i for i, p in enumerate(full.papers, 1)}
    rank_rr: dict[str, int] = {}
    if scorer is not None:
        rr = _context(lit, settings, papers=BIG, ranking="rerank", plans=plans, scorer=scorer)
        rank_rr = {p.paper_id: i for i, p in enumerate(rr.papers, 1)}
    cut_ctx = {
        n: {p.paper_id for p in _context(lit, settings, papers=n, plans=plans).papers}
        for n in PAPER_CUTS
    }
    rebuilt = _context(lit, settings, papers=top, plans=plans)
    stored_ids = {p.paper_id for p in stored.papers} if stored else set()
    row = RunRow(
        label=label,
        pool_papers=len(lit.papers),
        candidates=len(cands),
        scored_papers=scored_n,
        unscored_papers=len(cands) - scored_n,
        papers_without_passage=len(lit.papers) - len(cands),
        stored_papers=len(stored_ids),
        stored_matches_rebuild={p.paper_id for p in rebuilt.papers} == stored_ids,
        ranking=settings.planner.judge_paper_ranking,
    )
    targets = [("E", normalize_paper_id(i)) for i in item.expected_ids] + [
        ("N", normalize_paper_id(i)) for i in item.neighbor_ids
    ]
    for role, target in targets:
        ref: PaperRef | None = next((p for p in lit.papers if target in _ids(p)), None)
        pr = PaperRow(target, role, ref is not None, ref.in_local_kb if ref else None)
        if ref is not None:
            ps = by_paper.get(ref.paper_id, [])
            pr.passages = [
                f"{x.passage_id} {x.kind} {x.source.value} score={x.score} chars={len(x.text)}"
                for x in ps
            ]
            pr.scored = _best(ps) is not None
            pr.rank = rank.get(ref.paper_id)
            pr.rank_rerank = rank_rr.get(ref.paper_id)
            pr.need_papers = pr.rank
            pr.in_stored_context = ref.paper_id in stored_ids
            pr.kept_at = {n: ref.paper_id in ids for n, ids in cut_ctx.items()}
            for k in range(0, len(cands) + 1):
                if ref.paper_id in _reserve_ids(lit, top, k):
                    pr.reserve_needed = k
                    break
        row.papers.append(pr)
    return row


def collect(
    roots: Sequence[Path],
    item: BenchmarkItem,
    settings: Settings,
    scorer: PassageScorer | None = None,
) -> tuple[list[RunRow], list[str]]:
    rows: list[RunRow] = []
    skipped: list[str] = []
    idea = _fold(item.idea)
    for root in roots:
        for path in sorted(root.rglob("*.checkpoints.sqlite")):
            label = f"{path.parent.name}/{path.name.removesuffix('.checkpoints.sqlite')}"
            values = read_channel_values(path)
            if isinstance(values, str):
                skipped.append(f"{label}: {values}")
            elif _fold(str(values.get("idea", ""))) != idea:
                continue  # another idea: not a skip worth listing
            elif values.get("literature") is None:
                skipped.append(f"{label}: no merged literature")
            else:
                rows.append(analyse_run(values, item, label, settings, scorer))
    return rows, skipped


def render(
    rows: list[RunRow], item: BenchmarkItem, skipped: list[str], settings: Settings, scorer: str
) -> str:
    p = settings.planner
    out = [
        f"Settings: judge_max_papers={p.judge_max_papers}, "
        f"judge_max_passages_per_paper={p.judge_max_passages_per_paper}, "
        f"paper ranking={p.judge_paper_ranking}, rerank scorer={scorer}. "
        f"Runs analysed: {len(rows)}; skipped: {len(skipped)}.",
        "",
        f"Idea: {' '.join(item.idea.split())}",
        f"E (any_of) = {', '.join(item.expected_ids)}; N = {', '.join(item.neighbor_ids) or '-'}",
        "",
    ]
    for r in rows:
        out += [
            f"## {r.label}",
            "",
            f"Pool {r.pool_papers} papers; {r.candidates} with a passage (judge candidates), "
            f"of which {r.scored_papers} scored and {r.unscored_papers} unscored; "
            f"{r.papers_without_passage} without passage. Stored context {r.stored_papers} papers; "
            f"rebuild with today's code gives the same papers: "
            f"{'yes' if r.stored_matches_rebuild else 'NO'}.",
            "",
            "| role | paper | in pool | local KB | scored | rank (score) | rank (rerank) | "
            "in stored ctx | kept at 15/20/25/30 | reserved unscored slots needed |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for x in r.papers:
            kept = (
                "/".join("y" if x.kept_at.get(n) else "n" for n in PAPER_CUTS) if x.in_pool else "-"
            )
            out.append(
                f"| {x.role} | {x.target} | {'yes' if x.in_pool else 'no'} | {x.in_local_kb} | "
                f"{'yes' if x.scored else 'no'} | {x.rank} | {x.rank_rerank} | "
                f"{'yes' if x.in_stored_context else 'no'} | {kept} | {x.reserve_needed} |"
            )
        out.append("")
        for x in r.papers:
            for line in x.passages:
                out.append(f"- {x.target}: {line}")
        out.append("")
    if skipped:
        out += ["Skipped:", *[f"- {s}" for s in skipped], ""]
    return "\n".join(out) + "\n"


def compare(
    roots: Sequence[Path], items: Sequence[BenchmarkItem], settings: Settings, ks: Sequence[int]
) -> str:
    """Old (K=0) vs new ranking: per idea and run, is an expected (E) or neighbour (N) paper in
    the judge context built by today's build_judge_context with K reserved external slots, and
    the CPU time of one context build. Restores the module constant afterwards."""
    saved = external_rank.EXTERNAL_RESERVED_SLOTS
    head = ["idea", "run", *[f"K={k} E/N" for k in ks], *[f"ms K={k}" for k in ks]]
    out = [
        "| " + " | ".join(head) + " |",
        "| " + " | ".join("---" for _ in head) + " |",
    ]
    try:
        for item in items:
            idea = _fold(item.idea)
            exp = {normalize_paper_id(i) for i in item.expected_ids}
            nb = {normalize_paper_id(i) for i in item.neighbor_ids}
            for root in roots:
                for path in sorted(root.rglob("*.checkpoints.sqlite")):
                    values = read_channel_values(path)
                    if isinstance(values, str) or values.get("literature") is None:
                        continue
                    if _fold(str(values.get("idea", ""))) != idea:
                        continue
                    lit: MergedLiterature = values["literature"]
                    plans = list(values.get("plans", []))
                    cells: list[str] = []
                    times: list[str] = []
                    for k in ks:
                        external_rank.EXTERNAL_RESERVED_SLOTS = k
                        t0 = time.process_time()
                        ctx = _context(
                            lit, settings, papers=settings.planner.judge_max_papers, plans=plans
                        )
                        times.append(f"{(time.process_time() - t0) * 1000:.1f}")
                        have = set()
                        for p in ctx.papers:
                            have |= _ids(p)
                        cells.append(f"{len(exp & have)}/{len(nb & have)}")
                    label = f"{path.parent.name}/{path.name.removesuffix('.checkpoints.sqlite')}"
                    out.append(f"| {item.id} | {label} | {' | '.join([*cells, *times])} |")
    finally:
        external_rank.EXTERNAL_RESERVED_SLOTS = saved
    return "\n".join(out) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, action="append", required=True)
    ap.add_argument("--idea", default="dev-05", help="benchmark item id")
    ap.add_argument("--benchmark", type=Path, default=PROJECT_ROOT / "benchmarks/novelty/dev.yaml")
    ap.add_argument("--scorer", choices=("none", "local"), default="none")
    ap.add_argument("--out", type=Path)
    ap.add_argument(
        "--compare", help="comma list of K (reserved external slots), 0 = old ranking; all ideas"
    )
    args = ap.parse_args(argv)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]  # never reads .env
    item = next((i for i in load_benchmark(args.benchmark) if i.id == args.idea), None)
    if item is None:
        ap.error(f"idea {args.idea!r} is not in {args.benchmark}")
    if args.compare:
        ks = [int(k) for k in args.compare.split(",")]
        text = compare(args.root, load_benchmark(args.benchmark), settings, ks)
        if args.out:
            args.out.write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        return 0
    scorer = local_scorer(settings) if args.scorer == "local" else None
    rows, skipped = collect(args.root, item, settings, scorer)
    text = render(rows, item, skipped, settings, scorer.name if scorer else "none")
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
