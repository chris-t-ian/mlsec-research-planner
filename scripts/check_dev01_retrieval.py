"""Offline retrieval check for one benchmark idea (default dev-01; free: no network, no LLM, no
API key; analysis only, changes no setting).

    uv run python scripts/check_dev01_retrieval.py --root <runs dir> [--root ...] \\
        [--idea dev-01] [--benchmark benchmarks/novelty/dev.yaml] \\
        [--processed-dir data/processed] [--out report.md]

Question: the judge says `target` is uncovered although the expected paper is in the pool. Is
the evidence (a) in no retrievable text we have, (b) retrieved but cut before the judge, or
(c) in the judge context? For every stored run of the idea the script lists each passage of the
expected and neighbour papers in the merged literature (source, length, term mentions), whether
it is in the stored judge context, its rank inside the paper and the paper's rank, and replays
the real build_judge_context with judge_max_passages_per_paper 1..5 (autonomy.md section 3
range) to see whether an Adult-mentioning passage of the expected paper would reach the judge.
The local KB text is read from the processed chunk files (the plain-text source of the index;
no Chroma store is opened, nothing is written).

Checkpoints are opened read-only and immutable (see check_saturation.py, whose reader is reused).
Output is deterministic Markdown (stdout or --out); runs are sorted by path.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_saturation import _fold, _ids, read_channel_values

from mlsec_planner.agent.planner.deps import JudgeContextDeps
from mlsec_planner.agent.planner.nodes import build_judge_context
from mlsec_planner.agent.planner.passage_scorer import PassageScorer
from mlsec_planner.benchmark.novelty import BenchmarkItem, load_benchmark
from mlsec_planner.config import PROJECT_ROOT, Settings
from mlsec_planner.contracts import JudgeContext, MergedLiterature, Passage
from mlsec_planner.events import NullSink
from mlsec_planner.tools.sources.ids import normalize_paper_id

BIG = 10_000
CAPS = (1, 2, 3, 4, 5)
TERMS: dict[str, re.Pattern[str]] = {
    "Adult": re.compile(r"\badult\b", re.I),
    "TVAE": re.compile(r"\btvae\b", re.I),
    "CTGAN": re.compile(r"\bctgan\b", re.I),
    "LR": re.compile(r"likelihood[- ]ratio|\bgen-lra\b|\blra\b", re.I),
    "DCR": re.compile(r"\bdcr\b|distance[- ]to[- ]closest", re.I),
}


def mentions(text: str) -> list[str]:
    return [name for name, rx in TERMS.items() if rx.search(text)]


def _cell(names: Sequence[str]) -> str:
    return ", ".join(names) if names else "-"


class CachingScorer:
    """Scores every (queries, text) once, so the five caps and the rebuild share one pass."""

    def __init__(self, inner: PassageScorer, *, focus_only: bool = False) -> None:
        self._inner = inner
        self.name = inner.name
        self.focus_only = focus_only
        self.focus: frozenset[str] | None = None  # paper ids; set per run by analyse_run
        self._cache: dict[tuple[tuple[str, ...], str], float] = {}

    def score(self, queries: list[str], passages: list[Passage]) -> list[float]:
        key = tuple(queries)
        skip = self.focus_only and self.focus is not None
        # focus_only: passages of other papers get 0.0 (their cut is then not the run's cut, but
        # the cut of one paper does not depend on the others; the cross-encoder is the slow part)
        todo = [
            p
            for p in passages
            if (key, p.text) not in self._cache and not (skip and p.paper_id not in self.focus)  # type: ignore[operator]
        ]
        if todo:
            for p, s in zip(todo, self._inner.score(queries, todo), strict=True):
                self._cache[(key, p.text)] = s
        return [self._cache.get((key, p.text), 0.0) for p in passages]


def local_scorer(settings: Settings, *, focus_only: bool = False) -> PassageScorer:
    """The run's own passage scorer: local cross-encoder, weights from the local HF cache only
    (no network, no LLM)."""
    import os

    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    from mlsec_planner.agent.planner.passage_scorer import RerankerPassageScorer
    from mlsec_planner.retrieval.rerank import CrossEncoderReranker

    reranker = CrossEncoderReranker.from_config(settings.retrieval)
    return CachingScorer(RerankerPassageScorer(reranker), focus_only=focus_only)


def _context(
    lit: MergedLiterature,
    settings: Settings,
    *,
    cap: int,
    papers: int,
    plans: list[Any] | None = None,
    scorer: PassageScorer | None = None,
) -> JudgeContext:
    cfg = settings.planner.model_copy(
        update={
            "judge_max_papers": papers,
            "judge_max_passages_per_paper": cap,
            "judge_paper_ranking": "score",
        }
    )
    deps = JudgeContextDeps(
        settings=settings.model_copy(update={"planner": cfg}), sink=NullSink(), scorer=scorer
    )
    state: Any = {"literature": lit, "plans": plans or []}
    return build_judge_context(state, deps)["judge_context"]


@dataclass
class PassageRow:
    target: str  # normalized benchmark id
    role: str  # E or N
    passage_id: str
    source: str
    kind: str
    length: int
    terms: list[str]
    score: float | None
    paper_rank: int | None  # 1-based rank of the paper in the full score ranking
    passage_rank: int  # 1-based rank inside the paper (judge selection order)
    in_context: bool  # in the stored judge context


@dataclass
class RunRow:
    label: str
    pivot: int
    pool_papers: int
    expected_retrieved: dict[str, bool]
    sources: dict[str, list[str]]  # expected id -> sources of its passages
    adult_retrieved: list[str]  # passage ids of E papers mentioning Adult
    adult_in_context: list[str]
    paper_rank: dict[str, int | None]  # E and N, rank in the stored context (None = absent)
    stored_matches_rebuild: bool
    queries: int
    adult_queries: int
    passages: list[PassageRow] = field(default_factory=list)
    counterfactual: dict[int, list[str]] = field(default_factory=dict)  # cap -> adult passage ids


def _same(
    rebuilt: JudgeContext,
    stored_ids: list[str],
    by_pid: dict[str, str],
    only: frozenset[str] | None,
) -> bool:
    mine = [x.passage_id for x in rebuilt.passages]
    if only is not None:  # focus-only scoring: compare the E/N papers' passages only
        mine = [i for i in mine if by_pid[i] in only]
        stored_ids = [i for i in stored_ids if by_pid.get(i) in only]
    return mine == stored_ids


def _groups(lit: MergedLiterature) -> dict[str, list[Passage]]:
    out: dict[str, list[Passage]] = {}
    for x in lit.passages:
        out.setdefault(x.paper_id, []).append(x)
    return out


def _passages_of(lit: MergedLiterature, target: str) -> list[Passage]:
    ids = {p.paper_id for p in lit.papers if target in _ids(p)}
    return [x for x in lit.passages if x.paper_id in ids]


def analyse_run(
    values: dict[str, Any],
    item: BenchmarkItem,
    label: str,
    settings: Settings,
    scorer: PassageScorer | None = None,
) -> RunRow:
    lit: MergedLiterature = values["literature"]
    stored: JudgeContext | None = values.get("judge_context")
    cap = settings.planner.judge_max_passages_per_paper
    top = settings.planner.judge_max_papers
    plans = list(values.get("plans", []))
    kw: dict[str, Any] = {"plans": plans, "scorer": scorer}
    focus = frozenset(
        x.paper_id
        for i in (*item.expected_ids, *item.neighbor_ids)
        for x in _passages_of(lit, normalize_paper_id(i))
    )
    if isinstance(scorer, CachingScorer):
        scorer.focus = focus
    narrow = isinstance(scorer, CachingScorer) and scorer.focus_only
    by_pid = {x.passage_id: x.paper_id for x in lit.passages}
    full = _context(lit, settings, cap=BIG, papers=BIG)  # the whole ranking, score order
    rebuilt = _context(lit, settings, cap=cap, papers=top, **kw)
    stored_ids = [x.passage_id for x in stored.passages] if stored else []
    stored_papers = stored.papers if stored else []
    in_stored = set(stored_ids)
    # Selection order inside a paper = the first cap at which the judge would see the passage
    # (relevance order for a paper over the cap when a scorer is given, else source score).
    widest = max((len(g) for g in _groups(lit).values()), default=1)
    first_cap: dict[str, int] = {}
    for c in range(1, widest + 1):
        for x in _context(lit, settings, cap=c, papers=BIG, **kw).passages:
            first_cap.setdefault(x.passage_id, c)
    targets = [("E", normalize_paper_id(i)) for i in item.expected_ids] + [
        ("N", normalize_paper_id(i)) for i in item.neighbor_ids
    ]
    findings = list(values.get("findings", []))
    queries = [q for f in findings for _, q in f.queries_run]
    row = RunRow(
        label=label,
        pivot=lit.pivot,
        pool_papers=len(lit.papers),
        expected_retrieved={},
        sources={},
        adult_retrieved=[],
        adult_in_context=[],
        paper_rank={},
        stored_matches_rebuild=_same(rebuilt, stored_ids, by_pid, focus if narrow else None),
        queries=len(queries),
        adult_queries=sum(1 for q in queries if TERMS["Adult"].search(q)),
    )
    for role, target in targets:
        ps = _passages_of(lit, target)
        if role == "E":
            row.expected_retrieved[target] = bool(ps)
            row.sources[target] = sorted({f"{x.source.value}/{x.kind}" for x in ps})
        row.paper_rank[target] = next(
            (i for i, p in enumerate(stored_papers, 1) if target in _ids(p)), None
        )
        if not ps:
            continue
        pid = ps[0].paper_id
        full_rank = next((i for i, p in enumerate(full.papers, 1) if p.paper_id == pid), None)
        for x in sorted(ps, key=lambda x: (first_cap[x.passage_id], x.passage_id)):
            pos = first_cap[x.passage_id]
            hit = mentions(x.text)
            row.passages.append(
                PassageRow(
                    target, role, x.passage_id, x.source.value, x.kind, len(x.text), hit,
                    x.score, full_rank, pos, x.passage_id in in_stored,
                )
            )  # fmt: skip
            if role == "E" and "Adult" in hit:
                row.adult_retrieved.append(x.passage_id)
                if x.passage_id in in_stored:
                    row.adult_in_context.append(x.passage_id)
    expected = {normalize_paper_id(i) for i in item.expected_ids}
    for c in CAPS:
        ctx = _context(lit, settings, cap=c, papers=top, **kw)
        row.counterfactual[c] = sorted(
            x.passage_id
            for x in ctx.passages
            if "Adult" in mentions(x.text)
            and any(t in _ids(p) for p in ctx.papers if p.paper_id == x.paper_id for t in expected)
        )
    return row


def kb_chunks(processed_dir: Path, arxiv_id: str) -> list[dict[str, Any]] | None:
    """Chunks of one paper from the processed jsonl (None = file missing)."""
    path = processed_dir / f"{arxiv_id.removeprefix('arxiv:')}.jsonl"
    if not path.is_file():
        return None
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def chunk_passage_id(arxiv_id: str, chunk_id: str) -> str:
    """'2508.21146:5:0' -> 'arxiv:2508.21146#5:0' (the id the local KB source gives it)."""
    paper, _, rest = chunk_id.partition(":")
    return f"arxiv:{paper}#{rest}"


def render(
    rows: list[RunRow],
    item: BenchmarkItem,
    skipped: list[str],
    settings: Settings,
    processed_dir: Path,
    scorer_name: str = "none",
) -> str:
    p = settings.planner
    exp = [normalize_paper_id(i) for i in item.expected_ids]
    lines = [
        f"# Retrieval check {item.id} (generated by scripts/check_dev01_retrieval.py)",
        "",
        f"Settings: judge_max_passages_per_paper={p.judge_max_passages_per_paper}, "
        f"judge_max_papers={p.judge_max_papers}, paper ranking=score, "
        f"lit_top_k={p.lit_top_k}, passage scorer={scorer_name}. Runs analysed: {len(rows)}; "
        f"skipped: {len(skipped)}.",
        "",
        f"Idea: {_fold(item.idea)}",
        f"E = {', '.join(item.expected_ids)}; N = {', '.join(item.neighbor_ids) or 'none'}",
        "Term flags: " + ", ".join(f"{k} = /{v.pattern}/i" for k, v in TERMS.items()),
        "",
    ]
    lines += kb_section(rows, exp, processed_dir)
    lines += [
        "## Per run",
        "",
        "Rank = paper rank inside the stored judge context (`-` = not in it). Adult passages "
        "= passages of E whose text mentions Adult. `rebuild ok` = the real "
        "build_judge_context on the stored literature with today's settings reproduces the "
        "stored context. Queries = all worker queries of the run (any pivot) / those naming "
        "Adult.",
        "",
        "| run | pivot | pool | E retrieved | E sources | E rank | N ranks | Adult passages "
        "retrieved | in judge context | rebuild ok | queries (Adult) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        e_rank = (
            " ".join("-" if r.paper_rank[t] is None else str(r.paper_rank[t]) for t in exp) or "n/a"
        )
        n_rank = (
            " ".join(
                "-" if rk is None else str(rk) for t, rk in r.paper_rank.items() if t not in exp
            )
            or "n/a"
        )
        lines.append(
            f"| {r.label} | {r.pivot} | {r.pool_papers} "
            f"| {'yes' if all(r.expected_retrieved.values()) else 'no'} "
            f"| {'; '.join(_cell(s) for s in r.sources.values())} | {e_rank} | {n_rank} "
            f"| {len(r.adult_retrieved)} | {len(r.adult_in_context)} "
            f"| {'yes' if r.stored_matches_rebuild else 'no'} | {r.queries} ({r.adult_queries}) |"
        )
    lines += [
        "",
        "## Passages of E and N papers per run",
        "",
        "Rank in paper = position in the judge's selection order (relevance order of the scorer "
        "when the paper has more passages than the cap, else source score); "
        "the first judge_max_passages_per_paper enter the context. Paper rank = rank in the "
        "full score ranking of the pool.",
        "",
        "| run | paper | role | passage | source | kind | chars | score | terms | paper rank "
        "| rank in paper | in judge context |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        for x in r.passages:
            score = "-" if x.score is None else f"{x.score:.4f}"
            lines.append(
                f"| {r.label} | {x.target} | {x.role} | {x.passage_id} | {x.source} | {x.kind} "
                f"| {x.length} | {score} | {_cell(x.terms)} | {x.paper_rank} | {x.passage_rank} "
                f"| {'yes' if x.in_context else 'no'} |"
            )
    lines += [
        "",
        "## Counterfactual: judge_max_passages_per_paper 1 to 5",
        "",
        "Cell = number of Adult-mentioning passages of E in the judge context built by the real "
        "build_judge_context from the stored literature (retrieved: how many such passages the "
        "run retrieved at all).",
        "",
        "| run | retrieved | " + " | ".join(f"cap {c}" for c in CAPS) + " |",
        "| --- | --- | " + " | ".join("---" for _ in CAPS) + " |",
    ]
    for r in rows:
        lines.append(
            f"| {r.label} | {len(r.adult_retrieved)} | "
            + " | ".join(str(len(r.counterfactual[c])) for c in CAPS)
            + " |"
        )
    lines += ["", *summary(rows, exp)]
    if skipped:
        lines += ["## Skipped", "", *[f"- {s}" for s in sorted(skipped)], ""]
    return "\n".join(lines)


def kb_section(rows: list[RunRow], exp: Sequence[str], processed_dir: Path) -> list[str]:
    lines = ["## Local KB (processed chunk files)", ""]
    retrieved: dict[str, int] = {}
    for r in rows:
        for x in r.passages:
            if x.role == "E":
                retrieved[x.passage_id] = retrieved.get(x.passage_id, 0) + 1
    for t in exp:
        chunks = kb_chunks(processed_dir, t)
        if chunks is None:
            lines += [
                f"- {t}: no processed file in {processed_dir.name}/ (not in the local KB)",
                "",
            ]
            continue
        total = sum(len(c["text"]) for c in chunks)
        lines += [
            f"- {t}: {len(chunks)} chunks, {total} characters of full text; Adult-mentioning "
            f"chunks: {sum(1 for c in chunks if 'Adult' in mentions(c['text']))}.",
            "",
            f"| chunk | section | chars | terms | retrieved in runs (of {len(rows)}) |",
            "| --- | --- | --- | --- | --- |",
        ]
        for c in chunks:
            hit = mentions(c["text"])
            pid = chunk_passage_id(t, c["id"])
            if hit or pid in retrieved:
                lines.append(
                    f"| {pid} | {c['section']} | {len(c['text'])} | {_cell(hit)} "
                    f"| {retrieved.get(pid, 0)} |"
                )
        lines.append("")
        lines.append("Only chunks that mention a term or were retrieved are listed.")
        lines.append("")
    return lines


def summary(rows: list[RunRow], exp: Sequence[str]) -> list[str]:
    n = len(rows)
    got = sum(1 for r in rows if all(r.expected_retrieved.values()))
    adult = sum(1 for r in rows if r.adult_retrieved)
    ctx = sum(1 for r in rows if r.adult_in_context)
    lines = [
        "## Summary",
        "",
        f"- Runs: {n}; expected paper retrieved: {got}; with an Adult passage of E retrieved: "
        f"{adult}; with one in the judge context: {ctx}.",
    ]
    for c in CAPS:
        lines.append(
            f"- cap {c}: Adult passage of E in the judge context in "
            f"{sum(1 for r in rows if r.counterfactual[c])} of {n} runs."
        )
    lines.append("")
    return lines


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


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, action="append", required=True)
    ap.add_argument("--idea", default="dev-01", help="benchmark item id")
    ap.add_argument("--benchmark", type=Path, default=PROJECT_ROOT / "benchmarks/novelty/dev.yaml")
    ap.add_argument("--processed-dir", type=Path, default=PROJECT_ROOT / "data/processed")
    ap.add_argument(
        "--scorer",
        choices=("local", "local-focus", "none"),
        default="local-focus",
        help="passage scorer of build_judge_context: the run's local cross-encoder (default; "
        "weights from the local cache only; slow: scores every passage of the pool), local-focus "
        "(same scorer, only the passages of the expected/neighbour papers; about 10x faster) or "
        "none (cut by source score)",
    )
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]  # never reads .env
    item = next((i for i in load_benchmark(args.benchmark) if i.id == args.idea), None)
    if item is None:
        ap.error(f"idea {args.idea!r} is not in {args.benchmark}")
    scorer = (
        None if args.scorer == "none" else local_scorer(settings, focus_only="focus" in args.scorer)
    )
    rows, skipped = collect(args.root, item, settings, scorer)
    text = render(
        rows, item, skipped, settings, args.processed_dir, scorer.name if scorer else "none"
    )
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
