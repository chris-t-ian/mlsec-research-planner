"""Offline replay of the judge context in both paper-ranking modes (D42).

    uv run python scripts/replay_judge_context.py [--runs-dir runs/e2e] [--out report.md]

Reads runs/e2e/*.json (read-only), rebuilds the judge context with planner.judge_paper_ranking
"score" and "rerank" (real local cross-encoder, the same PassageScorer as the graph) and prints
Markdown: per run the rank of every expected / neighbor id of benchmarks/novelty/dev.yaml in both
modes, the papers entering and leaving the top judge_max_papers, and the scorer wall time.
No LLM call, no network (guard below), no API key.
"""

from __future__ import annotations

import os

# Before any import that can pull in huggingface_hub or transformers.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

import argparse
import json
import socket
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from mlsec_planner.agent.planner.deps import JudgeContextDeps
from mlsec_planner.agent.planner.nodes import build_judge_context
from mlsec_planner.agent.planner.passage_scorer import PassageScorer
from mlsec_planner.benchmark.novelty import BenchmarkItem, load_benchmark
from mlsec_planner.config import PROJECT_ROOT, Settings
from mlsec_planner.contracts import MergedLiterature, Passage, ResearchPlan, Source
from mlsec_planner.events import NullSink
from mlsec_planner.tools.sources.ids import normalize_paper_id

BENCHMARK = PROJECT_ROOT / "benchmarks" / "novelty" / "dev.yaml"
MODES = ("score", "rerank")


class NetworkBlockedError(RuntimeError):
    """A network connection was attempted during the replay."""


def block_network() -> Callable[[], None]:
    """No LLM or network calls: drop the API key, force offline model loading and make any
    socket connect raise. Returns a function that restores the previous state."""
    saved_connect = socket.socket.connect
    saved_env = {
        k: os.environ.get(k)
        for k in ("OPENROUTER_API_KEY", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")
    }

    def refuse(self: socket.socket, address: Any) -> None:
        if isinstance(address, tuple):  # AF_INET / AF_INET6; unix sockets stay allowed
            raise NetworkBlockedError("network access is blocked during the replay")
        saved_connect(self, address)

    socket.socket.connect = refuse  # type: ignore[method-assign]
    os.environ.pop("OPENROUTER_API_KEY", None)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"

    def restore() -> None:
        socket.socket.connect = saved_connect  # type: ignore[method-assign]
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    return restore


class TimedScorer:
    """Wraps a PassageScorer: wall time of the real scoring, and a memo by passage id so the
    full-ranking pass does not score a passage twice."""

    def __init__(self, inner: PassageScorer) -> None:
        self.inner = inner
        self.name = inner.name
        self.elapsed = 0.0
        self.scored = 0
        self._memo: dict[tuple[str, str], float] = {}

    def score(self, queries: list[str], passages: list[Passage]) -> list[float]:
        key = "\x00".join(queries)
        todo = [p for p in passages if (key, p.passage_id) not in self._memo]
        if todo:
            start = time.perf_counter()
            scores = self.inner.score(queries, todo)
            self.elapsed += time.perf_counter() - start
            self.scored += len(todo)
            for p, s in zip(todo, scores, strict=True):
                self._memo[(key, p.passage_id)] = s
        return [self._memo[(key, p.passage_id)] for p in passages]


@dataclass
class ModeResult:
    judged: list[str]  # top judge_max_papers paper ids, in order
    ranking: list[str]  # all papers with a passage, ranked
    scorer_seconds: float
    scored_passages: int


@dataclass
class RunReplay:
    file: str
    idea_id: str | None
    skipped: str | None = None
    modes: dict[str, ModeResult] = field(default_factory=dict)
    expected: list[str] = field(default_factory=list)
    neighbors: list[str] = field(default_factory=list)
    aliases: dict[str, set[str]] = field(default_factory=dict)  # paper_id -> normalized ids
    max_papers: int = 0


def _fold(text: str) -> str:
    return " ".join(text.split())


def match_item(idea: str, items: list[BenchmarkItem]) -> BenchmarkItem | None:
    folded = _fold(idea)
    return next((i for i in items if _fold(i.idea) == folded), None)


def load_run_state(data: dict[str, Any]) -> tuple[MergedLiterature, ResearchPlan] | str:
    """(literature, plan) of a stored run, or the reason it cannot be replayed."""
    lit = data.get("literature")
    plans = data.get("plans")
    if not lit:
        return "no literature in the run (failed before merge)"
    if not plans:
        return "no plan in the run"
    try:
        literature = MergedLiterature.model_validate(lit)
        plan = ResearchPlan.model_validate(plans[-1])
    except ValidationError:
        return "literature or plan does not validate against the current contracts"
    if not literature.papers or not literature.passages:
        return "literature has no papers or no passages"
    return literature, plan


def _build(
    literature: MergedLiterature,
    plan: ResearchPlan,
    settings: Settings,
    mode: str,
    max_papers: int,
    scorer: TimedScorer,
) -> list[str]:
    cfg = settings.planner.model_copy(
        update={"judge_paper_ranking": mode, "judge_max_papers": max_papers}
    )
    state: dict[str, Any] = {"literature": literature, "plans": [plan]}
    deps = JudgeContextDeps(settings.model_copy(update={"planner": cfg}), NullSink(), scorer)
    context = build_judge_context(state, deps)["judge_context"]  # type: ignore[arg-type]
    return [p.paper_id for p in context.papers]


def replay_mode(
    literature: MergedLiterature,
    plan: ResearchPlan,
    settings: Settings,
    mode: str,
    scorer: PassageScorer,
) -> ModeResult:
    timed = TimedScorer(scorer)
    n = settings.planner.judge_max_papers
    judged = _build(literature, plan, settings, mode, n, timed)
    seconds, scored = timed.elapsed, timed.scored  # time of the real (top-N) build
    ranking = _build(literature, plan, settings, mode, max(len(literature.papers), 1), timed)
    return ModeResult(judged, ranking, seconds, scored)


def replay_run(
    path: Path,
    items: list[BenchmarkItem],
    settings: Settings,
    scorer: PassageScorer,
) -> RunReplay:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return RunReplay(path.name, None, skipped="file is not readable JSON")
    item = match_item(str(data.get("idea", "")), items)
    replay = RunReplay(path.name, item.id if item else None)
    loaded = load_run_state(data)
    if isinstance(loaded, str):
        replay.skipped = loaded
        return replay
    literature, plan = loaded
    if item:
        replay.expected, replay.neighbors = list(item.expected_ids), list(item.neighbor_ids)
    replay.max_papers = settings.planner.judge_max_papers
    replay.aliases = {
        p.paper_id: {normalize_paper_id(i) for i in (p.paper_id, *p.alt_ids)}
        for p in literature.papers
    }
    for mode in MODES:
        result = replay_mode(literature, plan, settings, mode, scorer)
        replay.modes[mode] = result
    return replay


def rank_label(replay: RunReplay, mode: str, wanted: str) -> str:
    result = replay.modes[mode]
    norm = normalize_paper_id(wanted)
    for pos, paper_id in enumerate(result.ranking, start=1):
        if norm in replay.aliases[paper_id]:
            if pos <= replay.max_papers:
                return str(pos)
            return f"{pos} (retrieved, outside top {replay.max_papers})"
    if any(norm in ids for ids in replay.aliases.values()):
        return "retrieved, no passage"
    return "not retrieved"


def render(replays: list[RunReplay], scorer_name: str) -> str:
    lines = [
        "# Judge paper ranking replay: score vs rerank",
        "",
        f"Scorer: {scorer_name}. No LLM call, no network. Rank = position among all retrieved "
        "papers that have a passage (1 = best); the judge sees the top judge_max_papers.",
        "",
    ]
    for r in replays:
        lines += [f"## {r.file} ({r.idea_id or 'idea not in benchmark'})", ""]
        if r.skipped:
            lines += [f"Skipped: {r.skipped}.", ""]
            continue
        lines += ["| role | id | score mode | rerank mode |", "| --- | --- | --- | --- |"]
        for role, ids in (("expected", r.expected), ("neighbor", r.neighbors)):
            for wanted in ids:
                cells = [rank_label(r, m, wanted) for m in MODES]
                lines.append(f"| {role} | {wanted} | {cells[0]} | {cells[1]} |")
        s, k = r.modes["score"], r.modes["rerank"]
        entering = [p for p in k.judged if p not in s.judged]
        leaving = [p for p in s.judged if p not in k.judged]
        lines += [
            "",
            f"- Top {r.max_papers} of {len(s.ranking)} ranked papers; "
            f"entering with rerank: {', '.join(entering) or 'none'}; "
            f"leaving: {', '.join(leaving) or 'none'}.",
            f"- Scorer wall time: score mode {s.scorer_seconds:.1f} s "
            f"({s.scored_passages} passages), rerank mode {k.scorer_seconds:.1f} s "
            f"({k.scored_passages} passages).",
            "",
        ]
    return "\n".join(lines)


def warm_up(scorer: PassageScorer) -> None:
    """Load the model before any timing starts."""
    probe = Passage(
        passage_id="local:warmup#0",
        paper_id="local:warmup",
        kind="chunk",
        text="warm up",
        source=Source.LOCAL_KB,
        score=0.0,
    )
    scorer.score(["warm up"], [probe])


def run(
    runs_dir: Path,
    benchmark: Path,
    settings: Settings,
    scorer: PassageScorer,
    only: list[str] | None = None,
) -> str:
    items = load_benchmark(benchmark)
    warm_up(scorer)
    files = sorted(f for f in runs_dir.glob("*.json") if only is None or f.name in only)
    replays = []
    for f in files:
        print(f"replaying {f.name} ...", file=sys.stderr, flush=True)
        replays.append(replay_run(f, items, settings, scorer))
    return render(replays, scorer.name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--runs-dir", type=Path, default=PROJECT_ROOT / "runs" / "e2e")
    parser.add_argument("--benchmark", type=Path, default=BENCHMARK)
    parser.add_argument(
        "--only", nargs="+", default=None, metavar="FILE", help="run file names to replay"
    )
    parser.add_argument("--out", type=Path, default=None, help="write Markdown here, not stdout")
    args = parser.parse_args(argv)
    restore = block_network()
    try:
        from mlsec_planner.agent.planner.wiring import passage_scorer

        settings = Settings(_env_file=None)  # type: ignore[call-arg]  # never reads .env
        scorer = passage_scorer(settings, None)
        assert scorer is not None
        text = run(args.runs_dir, args.benchmark, settings, scorer, args.only)
    finally:
        restore()
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    else:
        sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
