"""Benchmark eval runner with REAL OpenRouter calls (costs money; run only with Chris's go).

    uv run python scripts/run_eval.py --benchmark benchmarks/novelty/dev.yaml --repeats 3 \\
        --budget-per-run 0.15 --max-total 2.00 [--ideas dev-01,dev-02] \\
        [--sources local_kb,arxiv,openalex|all] [--out DIR] [--seed 0] [--dry-run]
    uv run python scripts/run_eval.py --summarize-only DIR [--seed 0]

Runs the full graph (planner, Gate 1, literature, judge, designer, critic, Gate 2, writer) on
every item of the benchmark, --repeats times, with the models from config/settings.yaml (no
override). Gate 1 and Gate 2 are approved automatically (revise is never automated). The agent
sees agent_input(item) only (the idea text); labels, notes and expected ids stay in this script.
Order: idea-major (all repeats of an item together). One JSON record and one checkpoint per run
in runs/eval/<timestamp>/ (git-ignored), then summary.json and summary.md.
Safety as in the bake-off: everything is validated before the first call; before each run the
measured spend plus --budget-per-run must fit --max-total (micro-USD), else the rest is skipped;
a run that raised is charged its full budget; --dry-run makes no LLM or network call and writes
nothing; --summarize-only rebuilds the summary from the stored records.
Summary: per item and overall, verdict accuracy, expected-paper retrieval rate (merged
literature), citation rate (expected paper cited with a verified quote), design-reached rate and
mean cost; overall values with a 95 % cluster-bootstrap CI (items resampled, then runs within
each chosen item; --seed, --resamples) and n items / n runs. A run whose judge ran but gave no
assessment is a judge failure: listed, left out of the accuracy and citation denominators.
Test sets: a benchmark file whose name starts with "test" is refused unless --allow-test-set
(Chris only). Langfuse traces (one session per run id, tags eval + stamp) when tracing is on,
unless --no-trace; test-set runs are never traced. Not part of the test suite.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import functools
import importlib.util
import itertools
import json
import logging
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from mlsec_planner.agent.planner.builder import initial_state
from mlsec_planner.agent.planner.prompt_check import validate_prompts
from mlsec_planner.agent.planner.run_summary import design_summary
from mlsec_planner.agent.planner.wiring import Wiring, build_graph_deps, check_critic_provider
from mlsec_planner.benchmark.novelty import BenchmarkItem, agent_input, load_benchmark
from mlsec_planner.benchmark.stats import DEFAULT_RESAMPLES, BootstrapResult, cluster_bootstrap
from mlsec_planner.config import (
    PROJECT_ROOT,
    ConfigError,
    Settings,
    configure_logging,
    get_settings,
)
from mlsec_planner.contracts import PlannerState, RunStatus, Source
from mlsec_planner.events import NullSink
from mlsec_planner.llm import LLMConfigError, open_run_store
from mlsec_planner.llm_replay import RunReplayStore, StagedReplayStore, commit_staged
from mlsec_planner.retrieval.strategies import RetrievalDeps
from mlsec_planner.tools.sources.ids import normalize_paper_id
from mlsec_planner.tools.sources.local_kb import LocalKBConfigError
from mlsec_planner.tracing import make_run_tracer

logger = logging.getLogger("run_eval")

OUT_ROOT = PROJECT_ROOT / "runs" / "eval"
TEST_SET_NOTICE = "test set: run by Chris with --allow-test-set"
DEFAULT_SOURCES = "local_kb,arxiv,openalex"  # no Semantic Scholar unless named (Chris, D38)


class EvalSetupError(Exception):
    """A refusal before any call (bad ids, budget, output path, test-set guard)."""


def _load(name: str) -> Any:
    """A sibling script, loaded by path (its functions are reused, not copied)."""
    path = Path(__file__).resolve().parent / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # pydantic resolves annotations through sys.modules
    spec.loader.exec_module(mod)
    return mod


bakeoff = _load("run_bakeoff")
NodeCost = bakeoff.NodeCost


# --------------------------------------------------------------------------- records


class EvalRecord(BaseModel):
    item_id: str
    repeat: int = 1  # 1-based
    outcome: str  # "ok" | "failed" | "skipped"
    error: str | None = None
    status: str | None = None  # RunStatus of the graph run
    verdict: str | None = None
    expected_verdict: str
    acceptable_verdicts: list[str]
    acceptable: bool = False  # verdict in acceptable_verdicts
    uncovered_dimension: str | None = None
    dimension_conflict: str | None = None
    quotes_verified: int = 0
    quotes_failed: int = 0
    expected_ids: list[str]
    expected_in_literature: list[str] = []  # merged literature (what the workers retrieved)
    expected_in_context: list[str] = []  # judge context (what the judge saw)
    expected_cited: list[str] = []  # cited with at least one verified quote
    design_reached: bool = False
    template: str | None = None
    config_valid: bool | None = None
    critic_checks: dict[str, str] = {}
    overclaim_status: str | None = None
    overclaim_findings: int = 0
    revisions: int = 0
    gate2_reached: bool = False
    tool_errors: int = 0
    sources_failed: list[str] = []
    cost_usd: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    per_node: dict[str, Any] = {}
    wall_s: float = 0.0
    judge_failed: bool = False


def _base(item: BenchmarkItem, outcome: str, error: str | None = None, repeat: int = 1) -> Any:
    return EvalRecord(
        item_id=item.id,
        repeat=repeat,
        outcome=outcome,
        error=error,
        expected_verdict=item.expected_verdict.value,
        acceptable_verdicts=[v.value for v in item.acceptable_verdicts],
        expected_ids=list(item.expected_ids),
    )


def expected_in_context(item: BenchmarkItem, state: PlannerState) -> list[str]:
    context = state.get("judge_context")
    if context is None:
        return []
    have = {normalize_paper_id(i) for p in context.papers for i in (p.paper_id, *p.alt_ids)}
    return [e for e in item.expected_ids if normalize_paper_id(e) in have]


def record_from_state(
    item: BenchmarkItem, state: PlannerState, wall_s: float, repeat: int = 1
) -> EvalRecord:
    assessment = state.get("assessment")
    score = bakeoff.score_assessment(item, assessment)
    calls = state.get("llm_calls", [])
    report = state.get("report")
    status = report.status if report is not None else state.get("status")
    per_node = bakeoff.cost_by_node(state)
    design = design_summary(state)
    lit = state.get("literature")
    return _base(item, "ok", repeat=repeat).model_copy(
        update={
            "status": status.value if status is not None else None,
            "verdict": score.verdict,
            "acceptable": score.verdict_ok,
            "uncovered_dimension": (
                assessment.judgement.uncovered_dimension if assessment is not None else None
            ),
            "dimension_conflict": (
                assessment.judgement.dimension_conflict() if assessment is not None else None
            ),
            "quotes_verified": score.quotes_verified,
            "quotes_failed": score.quotes_failed,
            "expected_in_literature": bakeoff.retrieved_expected(item, lit),
            "expected_in_context": expected_in_context(item, state),
            "expected_cited": score.expected_found,
            "design_reached": design.design_status == "designed",
            "template": design.template,
            "config_valid": design.config_valid,
            "critic_checks": design.critic_checks,
            "overclaim_status": design.overclaim_status,
            "overclaim_findings": design.overclaim_findings,
            "revisions": design.revisions,
            "gate2_reached": design.gate2_reached,
            "tool_errors": len(state.get("errors", [])),
            "sources_failed": [s.value for s in lit.sources_failed] if lit else [],
            "cost_usd": sum(c.usd for c in calls),
            "tokens_in": sum(c.tokens_in for c in calls),
            "tokens_out": sum(c.tokens_out for c in calls),
            "per_node": {k: v.model_dump() for k, v in per_node.items()},
            "wall_s": wall_s,
            "judge_failed": (
                "judge" in per_node and assessment is None and status == RunStatus.FAILED
            ),
        }
    )


# --------------------------------------------------------------------------- the run loop

WiringFactory = Callable[[Settings, Path], Wiring]
GraphRunner = Callable[..., Any]  # (wiring, state, run_id, auto_gate1, auto_gate2) -> state


def default_wiring_factory(sources: list[Source] | None) -> WiringFactory:
    """One infra per run, models from settings, no override."""

    def make(
        settings: Settings,
        checkpoint_path: Path,
        replay_store: StagedReplayStore | RunReplayStore | None = None,
    ) -> Wiring:
        retrieval = RetrievalDeps.from_settings(settings)
        return build_graph_deps(
            settings,
            NullSink(),
            checkpoint_path,
            retrieval,
            sources=sources,
            replay_store=replay_store,
        )

    return make


def run_one(
    settings: Settings,
    item: BenchmarkItem,
    budget: float,
    out: Path,
    wiring_factory: WiringFactory,
    graph_runner: GraphRunner,
    stamp: str,
    repeat: int,
) -> EvalRecord:
    """One (item, repeat) run. Any failure becomes a record with outcome "failed" (class name
    only)."""
    run_id = f"eval-{item.id}-r{repeat}-{stamp}"
    started = time.monotonic()
    staged = open_run_store(settings)  # record: commit on COMPLETED; replay: counter
    completed = False
    try:
        state = initial_state(settings, run_id=run_id, idea=agent_input(item), budget_usd=budget)
        checkpoint = out / f"{run_id}.checkpoints.sqlite"
        if staged is None:
            wiring = wiring_factory(settings, checkpoint)
        else:
            wiring = wiring_factory(settings, checkpoint, replay_store=staged)  # type: ignore[call-arg]
        result = graph_runner(wiring, state, run_id, "approve", "approve")  # closes the infra
        rec = record_from_state(item, result, time.monotonic() - started, repeat)
        completed = rec.status == RunStatus.COMPLETED.value
        return rec
    except Exception as exc:
        logger.warning("run %s failed (%s)", run_id, type(exc).__name__)
        logger.debug("run failed", exc_info=True)
        rec = _base(item, "failed", type(exc).__name__, repeat)
        return rec.model_copy(update={"wall_s": time.monotonic() - started})
    finally:
        if staged is not None:
            try:
                commit_staged(staged, completed=completed)
            except Exception:  # any commit error: the record is kept, the cache unchanged
                logger.error(
                    "run %s: committing the recorded LLM entries FAILED", run_id, exc_info=True
                )
                print("Recording could not be saved; the demo cache is unchanged.")


def record_path(out: Path, rec: EvalRecord) -> Path:
    return out / f"{bakeoff.slug(rec.item_id)}__r{rec.repeat}.json"


def run_eval(
    settings: Settings,
    items: Sequence[BenchmarkItem],
    *,
    repeats: int,
    budget_per_run: float,
    max_total: float,
    out: Path,
    wiring_factory: WiringFactory,
    graph_runner: GraphRunner,
    stamp: str | None = None,
    seed: int = 0,
    n_resamples: int = DEFAULT_RESAMPLES,
) -> list[EvalRecord]:
    """Idea-major. Before each run: measured spend + budget_per_run must fit max_total
    (micro-USD), else the run and all later ones are recorded as skipped. A run that raised is
    charged its full budget. Writes per-run JSON as it goes and the summary at the end."""
    stamp = stamp or dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    records: list[EvalRecord] = []
    spent = 0.0
    stop_reason = "done"
    try:
        for item, repeat in itertools.product(items, range(1, repeats + 1)):
            if stop_reason == "done" and round((spent + budget_per_run) * 1e6) > round(
                max_total * 1e6
            ):
                stop_reason = "cap"
                logger.warning(
                    "stopping before %s r%d: spent $%.4f + $%.2f would exceed --max-total $%.2f",
                    item.id,
                    repeat,
                    spent,
                    budget_per_run,
                    max_total,
                )
            if stop_reason != "done":
                records.append(_base(item, "skipped", "max-total reached", repeat))
                continue
            rec = run_one(
                settings, item, budget_per_run, out, wiring_factory, graph_runner, stamp, repeat
            )
            spent += rec.cost_usd if rec.outcome == "ok" else budget_per_run
            records.append(rec)
            record_path(out, rec).write_text(rec.model_dump_json(indent=2), encoding="utf-8")
    finally:
        write_summary(out, records, spent, max_total, stop_reason, seed, n_resamples)
    return records


# --------------------------------------------------------------------------- summary


def _clusters(
    records: Sequence[EvalRecord],
    population: Callable[[EvalRecord], bool],
    value: Callable[[EvalRecord], float],
) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    for r in records:
        if r.outcome != "skipped" and population(r):
            out.setdefault(r.item_id, []).append(value(r))
    return out


# name -> (population, value). Failed runs stay in the accuracy denominator (counted wrong);
# judge failures leave the accuracy and citation denominators (as in the bake-off).
METRICS: dict[str, tuple[Callable[[EvalRecord], bool], Callable[[EvalRecord], float]]] = {
    "verdict_accuracy": (lambda r: not r.judge_failed, lambda r: float(r.acceptable)),
    "expected_retrieval": (
        lambda r: r.outcome == "ok" and bool(r.expected_ids),
        lambda r: float(bool(r.expected_in_literature)),
    ),
    "citation": (
        lambda r: r.outcome == "ok" and bool(r.expected_ids) and not r.judge_failed,
        lambda r: float(bool(r.expected_cited)),
    ),
    "design_reached": (lambda r: r.outcome == "ok", lambda r: float(r.design_reached)),
    "mean_cost_usd": (lambda r: r.outcome == "ok", lambda r: r.cost_usd),
}
LABELS = {
    "verdict_accuracy": "verdict accuracy",
    "expected_retrieval": "expected-paper retrieval (merged literature)",
    "citation": "expected-paper citation (verified quote)",
    "design_reached": "design reached",
    "mean_cost_usd": "mean cost per run (USD)",
}


def summarize(
    records: Sequence[EvalRecord], *, seed: int = 0, n_resamples: int = DEFAULT_RESAMPLES
) -> dict[str, Any]:
    overall: dict[str, BootstrapResult] = {}
    per_item: dict[str, dict[str, Any]] = {}
    for name, (pop, val) in METRICS.items():
        clusters = _clusters(records, pop, val)
        overall[name] = cluster_bootstrap(
            list(clusters.values()), n_resamples=n_resamples, seed=seed
        )
        for item_id in dict.fromkeys(r.item_id for r in records):
            vals = clusters.get(item_id, [])
            per_item.setdefault(item_id, {})[name] = {
                "n": len(vals),
                "mean": (sum(vals) / len(vals)) if vals else None,
            }
    for item_id, row in per_item.items():
        mine = [r for r in records if r.item_id == item_id and r.outcome != "skipped"]
        row["runs"] = len(mine)
        row["failed_runs"] = sum(r.outcome == "failed" for r in mine)
        row["judge_failures"] = sum(r.judge_failed for r in mine)
    return {
        "overall": {k: v.model_dump() for k, v in overall.items()},
        "per_item": per_item,
        "judge_failures": [
            {"item": r.item_id, "repeat": r.repeat} for r in records if r.judge_failed
        ],
        "failed_runs": [
            {"item": r.item_id, "repeat": r.repeat, "error": r.error}
            for r in records
            if r.outcome == "failed"
        ],
        "skipped_runs": sum(r.outcome == "skipped" for r in records),
        "seed": seed,
        "n_resamples": n_resamples,
    }


def _fmt(row: dict[str, Any], name: str) -> str:
    cell = row[name]
    if cell["mean"] is None:
        return "-"
    if name == "mean_cost_usd":
        return f"{cell['mean']:.4f} (n={cell['n']})"
    return f"{cell['mean']:.0%} (n={cell['n']})"


def render_markdown(summary: dict[str, Any], spent: float, max_total: float, stop: str) -> str:
    lines = ["# Eval summary", "", "## Overall (95 % cluster bootstrap CI)", ""]
    lines += ["| metric | value [95 % CI] (n items, n runs) |", "|---|---|"]
    for name, label in LABELS.items():
        res = BootstrapResult.model_validate(summary["overall"][name])
        lines.append(f"| {label} | {res.format(percent=name != 'mean_cost_usd')} |")
    lines += ["", "## Per item", ""]
    heads = [LABELS[n] for n in METRICS]
    lines += [
        "| item | runs (failed) | judge failures | " + " | ".join(heads) + " |",
        "|---|---|---|" + "---|" * len(heads),
    ]
    for item_id, row in summary["per_item"].items():
        cells = " | ".join(_fmt(row, n) for n in METRICS)
        lines.append(
            f"| {item_id} | {row['runs']} ({row['failed_runs']}) | {row['judge_failures']} "
            f"| {cells} |"
        )
    lines.append("")
    if summary["judge_failures"]:
        listed = ", ".join(f"{j['item']} r{j['repeat']}" for j in summary["judge_failures"])
        lines.append(f"Judge failures (not in the accuracy and citation denominators): {listed}.")
    if summary["failed_runs"]:
        listed = ", ".join(
            f"{j['item']} r{j['repeat']} ({j['error']})" for j in summary["failed_runs"]
        )
        lines.append(f"Failed runs (counted as wrong verdicts): {listed}.")
    if summary["skipped_runs"]:
        lines.append(f"Skipped runs (cap reached): {summary['skipped_runs']}.")
    lines.append(
        f"Bootstrap: items resampled with replacement, then runs within each chosen item; "
        f"{summary['n_resamples']} resamples, seed {summary['seed']}, percentile interval. "
        "With fewer than 2 items: no CI."
    )
    lines.append(f"Measured total cost: ${spent:.4f} of --max-total ${max_total:.2f}.")
    lines.append(f"Stop reason: {stop}.")
    return "\n".join(lines) + "\n"


def write_summary(
    out: Path,
    records: Sequence[EvalRecord],
    spent: float,
    max_total: float,
    stop_reason: str,
    seed: int = 0,
    n_resamples: int = DEFAULT_RESAMPLES,
) -> None:
    summary = summarize(records, seed=seed, n_resamples=n_resamples)
    payload = {
        **summary,
        "spent_usd": spent,
        "max_total_usd": max_total,
        "stop_reason": stop_reason,
        "runs": [r.model_dump(mode="json") for r in records],
    }
    (out / "summary.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (out / "summary.md").write_text(
        render_markdown(summary, spent, max_total, stop_reason), encoding="utf-8"
    )


def summarize_only(
    directory: Path, *, seed: int = 0, n_resamples: int = DEFAULT_RESAMPLES
) -> list[EvalRecord]:
    """Rebuild summary.md / summary.json in `directory` from its per-run records
    (`<item>__r<n>.json`); no graph, model or network call. Spent, cap and stop reason come
    from an existing summary.json, else spent is the sum of the run costs."""
    if not directory.is_dir():
        raise EvalSetupError(f"--summarize-only: {directory} is not a directory")
    records: list[EvalRecord] = []
    for path in sorted(directory.glob("*__r*.json")):
        try:
            records.append(EvalRecord.model_validate_json(path.read_text(encoding="utf-8")))
        except (OSError, ValidationError) as exc:
            raise EvalSetupError(f"--summarize-only: cannot read record {path.name}") from exc
    if not records:
        raise EvalSetupError(f"--summarize-only: no per-run JSON records in {directory}")
    old: dict[str, Any] = {}
    with contextlib.suppress(OSError, json.JSONDecodeError):
        old = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    spent = float(old.get("spent_usd", sum(r.cost_usd for r in records if r.outcome == "ok")))
    write_summary(
        directory,
        records,
        spent,
        float(old.get("max_total_usd", spent)),
        str(old.get("stop_reason", "done")),
        seed,
        n_resamples,
    )
    return records


# --------------------------------------------------------------------------- CLI


def parse_sources(value: str) -> list[Source] | None:
    return None if value == "all" else [Source(n.strip()) for n in value.split(",")]


def is_test_set(path: Path) -> bool:
    return path.name.casefold().startswith("test")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--benchmark", type=Path, help="benchmark YAML (required to run)")
    parser.add_argument("--repeats", type=int, default=1, help="runs per item, default 1")
    parser.add_argument("--budget-per-run", type=float, help="USD per run (required to run)")
    parser.add_argument("--max-total", type=float, help="USD for the whole eval (required)")
    parser.add_argument("--ideas", default="all", help="comma-separated item ids (default all)")
    parser.add_argument(
        "--sources",
        default=DEFAULT_SOURCES,
        help="comma-separated subset of local_kb,arxiv,semantic_scholar,openalex, or 'all' "
        f"(default {DEFAULT_SOURCES}: Semantic Scholar only when named)",
    )
    parser.add_argument("--out", type=Path, default=None, help="default runs/eval/<timestamp>/")
    parser.add_argument("--seed", type=int, default=0, help="bootstrap seed, default 0")
    parser.add_argument("--resamples", type=int, default=DEFAULT_RESAMPLES)
    parser.add_argument("--allow-test-set", action="store_true", help="Chris only")
    parser.add_argument("--dry-run", action="store_true", help="plan and worst case; no calls")
    parser.add_argument(
        "--no-trace",
        action="store_true",
        help="no Langfuse traces even when tracing.enabled (settings.yaml) and keys are set",
    )
    parser.add_argument(
        "--summarize-only",
        type=Path,
        default=None,
        metavar="DIR",
        help="rebuild summary.md / summary.json in DIR from its records; no calls",
    )
    return parser


class Plan(BaseModel):
    items: list[str]
    repeats: int
    runs: int
    worst_case_usd: float
    budget_per_run: float
    max_total: float
    runs_fit: int
    sources: list[str]
    models: dict[str, str]
    warning: str | None = None


def make_plan(settings: Settings, args: argparse.Namespace, items: Sequence[BenchmarkItem]) -> Plan:
    """Every pre-run check, no LLM or network call. Raises EvalSetupError / ConfigError."""
    try:
        over = bakeoff.check_budget(
            settings, 1, len(items), args.budget_per_run, args.max_total, args.repeats
        )
        warning = (
            None
            if over is None
            else f"{len(items) * args.repeats} runs x ${args.budget_per_run:.2f} exceed "
            f"--max-total ${args.max_total:.2f}; the eval stops before the first run that "
            "no longer fits"
        )
        sources = bakeoff.check_sources(settings, parse_sources(args.sources))
    except bakeoff.BakeoffSetupError as exc:
        raise EvalSetupError(str(exc)) from exc
    check_critic_provider(settings)
    validate_prompts()
    runs = len(items) * args.repeats
    fit = min(runs, round(args.max_total * 1e6) // max(round(args.budget_per_run * 1e6), 1))
    m = settings.models
    return Plan(
        items=[i.id for i in items],
        repeats=args.repeats,
        runs=runs,
        worst_case_usd=round(runs * args.budget_per_run, 6),
        budget_per_run=args.budget_per_run,
        max_total=args.max_total,
        runs_fit=fit,
        sources=[s.value for s in sources],
        models={"main": m.main, "judge": m.judge, "critic": m.critic},
        warning=warning,
    )


def print_plan(plan: Plan) -> None:
    print("dry run: nothing is called, nothing is written")
    print(f"items: {len(plan.items)} ({', '.join(plan.items)}); repeats: {plan.repeats}")
    print(f"models (settings, no override): {plan.models}")
    print(f"sources: {', '.join(plan.sources)}")
    print(
        f"planned runs: {plan.runs}; worst case ${plan.worst_case_usd:.2f} "
        f"({plan.runs} x ${plan.budget_per_run:.2f}); --max-total ${plan.max_total:.2f}"
    )
    print(
        "order: idea-major (all repeats of an item together); Gate 1 and Gate 2 approved "
        f"automatically; runs that fit under the cap at worst case: {plan.runs_fit} of {plan.runs}"
    )
    if plan.warning:
        print(f"warning: {plan.warning}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.summarize_only is not None:
        try:
            summarize_only(args.summarize_only, seed=args.seed, n_resamples=args.resamples)
        except EvalSetupError as exc:
            print(f"Setup failed: {exc}", file=sys.stderr)
            return 2
        print((args.summarize_only / "summary.md").read_text(encoding="utf-8"))
        return 0
    if args.benchmark is None:
        parser.error("the following arguments are required: --benchmark")
    if is_test_set(args.benchmark) and not args.allow_test_set:  # before the file is opened
        print(TEST_SET_NOTICE)
        return 2
    missing = [
        f"--{n.replace('_', '-')}"
        for n in ("budget_per_run", "max_total")
        if getattr(args, n) is None
    ]
    if missing:
        parser.error(f"the following arguments are required: {', '.join(missing)}")

    try:
        settings = get_settings()
        configure_logging(settings.logging.level)
        by_id = {i.id: i for i in load_benchmark(args.benchmark)}
        ids = list(by_id) if args.ideas == "all" else [i.strip() for i in args.ideas.split(",")]
        unknown = [i for i in ids if i not in by_id]
        if unknown:
            raise EvalSetupError(f"unknown item ids {unknown}")
        if not ids:
            raise EvalSetupError("the benchmark has no items")
        items = [by_id[i] for i in ids]
        plan = make_plan(settings, args, items)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        out = args.out or OUT_ROOT / stamp
        try:
            bakeoff.check_out_dir(out)
        except bakeoff.BakeoffSetupError as exc:
            raise EvalSetupError(str(exc)) from exc
        chosen = parse_sources(args.sources)
    except (
        EvalSetupError,
        ConfigError,
        LLMConfigError,
        LocalKBConfigError,
        ValidationError,
        ValueError,
    ) as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        return 2

    if args.dry_run:
        print_plan(plan)
        return 0

    if plan.warning:
        print(f"warning: {plan.warning}", file=sys.stderr)
    e2e = bakeoff._load_e2e()
    graph_runner = e2e.run_graph
    # Test-set runs are never traced: their idea texts and outputs stay off Langfuse Cloud.
    no_trace = args.no_trace or is_test_set(args.benchmark)
    tracer = None if no_trace else make_run_tracer(settings, tags=["eval", stamp])
    if tracer is not None:
        graph_runner = functools.partial(e2e.run_graph, tracer=tracer)
    print(f"eval: {len(items)} items x {args.repeats} repeats, out {out}")
    try:
        records = run_eval(
            settings,
            items,
            repeats=args.repeats,
            budget_per_run=args.budget_per_run,
            max_total=args.max_total,
            out=out,
            wiring_factory=default_wiring_factory(chosen),
            graph_runner=graph_runner,
            stamp=stamp,
            seed=args.seed,
            n_resamples=args.resamples,
        )
    except KeyboardInterrupt:
        print("\ninterrupted; partial summary written")
        return 130
    print((out / "summary.md").read_text(encoding="utf-8"))
    return 0 if any(r.outcome == "ok" for r in records) else 1


if __name__ == "__main__":
    sys.exit(main())
