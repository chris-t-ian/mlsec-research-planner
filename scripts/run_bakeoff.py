"""Worker model bake-off with REAL OpenRouter calls (costs money; run only with Chris's go).

    uv run python scripts/run_bakeoff.py --models <id>[,<id>...] --budget-per-run 0.10 \\
        --max-total 2.00 [--ideas dev-01,dev-02] [--sources local_kb,arxiv,openalex|all] [--out DIR]

Runs the planner graph on the dev ideas (benchmarks/novelty/dev.yaml, read-only) once per
candidate worker model. The candidate replaces only the literature workers' model, in
memory; planner, judge and critic keep the configured models, planner.use_fallback_model is
forced off for every run (every LLMCall names the model that answered) and
config/settings.yaml is never written. Every candidate needs a price in models.prices.
Sources: default local_kb,arxiv,openalex (Semantic Scholar only when named; "all" = all
enabled sources).
Gate 1 is approved automatically. Writes one JSON per run, summary.json and summary.md to
runs/bakeoff/<timestamp>/ (git-ignored). Not part of the test suite.
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import logging
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol

from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel, ValidationError

from mlsec_planner.agent.planner.builder import initial_state
from mlsec_planner.agent.planner.wiring import Wiring, build_graph_deps, provider
from mlsec_planner.agent.planner.worker_tools import parse_request, tool_name
from mlsec_planner.benchmark.novelty import BenchmarkItem, agent_input, load_benchmark
from mlsec_planner.config import (
    PROJECT_ROOT,
    ConfigError,
    Settings,
    configure_logging,
    get_settings,
)
from mlsec_planner.contracts import NoveltyAssessment, PlannerState, Source
from mlsec_planner.events import NullSink
from mlsec_planner.llm import AttemptHooks, LLMConfigError
from mlsec_planner.retrieval.strategies import RetrievalDeps
from mlsec_planner.tools.sources.ids import normalize_paper_id
from mlsec_planner.tools.sources.local_kb import LocalKBConfigError

logger = logging.getLogger("run_bakeoff")

BENCHMARK = PROJECT_ROOT / "benchmarks" / "novelty" / "dev.yaml"
OUT_ROOT = PROJECT_ROOT / "runs" / "bakeoff"


class BakeoffSetupError(Exception):
    """A refusal before any call is made (bad model, missing price, budget, output path)."""


def _load_e2e() -> Any:
    """scripts/run_planner_e2e.py, loaded by path (its run_graph and Gate 1 helpers are reused)."""
    path = Path(__file__).resolve().parent / "run_planner_e2e.py"
    spec = importlib.util.spec_from_file_location("run_planner_e2e", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------------- scoring


class Score(BaseModel):
    verdict: str | None
    verdict_ok: bool
    cited_ids: list[str]
    expected_found: list[str]  # expected ids cited with at least one verified quote
    quotes_verified: int
    quotes_failed: int
    scored: bool  # verdict_ok AND (>= 1 expected id cited with a verified quote)


def score_assessment(item: BenchmarkItem, assessment: NoveltyAssessment | None) -> Score:
    """Benchmark score of one run: the verdict is acceptable AND at least one expected id is
    cited with a quote that was verified (not in failed_quotes). An item without expected
    ids (e.g. a no-prior-work label) needs only the verdict."""
    if assessment is None:
        return Score(
            verdict=None,
            verdict_ok=False,
            cited_ids=[],
            expected_found=[],
            quotes_verified=0,
            quotes_failed=0,
            scored=False,
        )
    verdict = assessment.judgement.verdict
    verdict_ok = verdict in item.acceptable_verdicts
    failed = {(q.passage_id, q.quote) for q in assessment.failed_quotes}
    cited: list[str] = []
    verified_ids: set[str] = set()
    n_ok = n_failed = 0
    for cw in assessment.judgement.closest_work:
        cited.append(cw.paper_id)
        for q in cw.quotes:
            if (q.passage_id, q.quote) in failed:
                n_failed += 1
            else:
                n_ok += 1
                verified_ids.add(normalize_paper_id(cw.paper_id))
    found = [e for e in item.expected_ids if normalize_paper_id(e) in verified_ids]
    return Score(
        verdict=verdict.value,
        verdict_ok=verdict_ok,
        cited_ids=cited,
        expected_found=found,
        quotes_verified=n_ok,
        quotes_failed=n_failed,
        scored=verdict_ok and (bool(found) or not item.expected_ids),
    )


# --------------------------------------------------------------------------- measuring


class SchemaCounter:
    """Counts worker tool calls whose arguments are not a valid SearchRequest (or that name
    an unknown tool). Counted per LLM answer, so calls beyond the worker's tool-call limit
    (never executed) can be included."""

    def __init__(self) -> None:
        self.failures = 0


class _CountingToolLLM:
    def __init__(self, inner: Any, known_tools: set[str], counter: SchemaCounter) -> None:
        self._inner = inner
        self._known = known_tools
        self._counter = counter

    def invoke_messages(
        self, messages: Sequence[BaseMessage], *, hooks: AttemptHooks | None = None
    ) -> AIMessage:
        ai: AIMessage = self._inner.invoke_messages(messages, hooks=hooks)
        for tc in ai.tool_calls:
            if tc["name"] not in self._known or isinstance(
                parse_request(tc["args"], max_results_cap=25), list
            ):
                self._counter.failures += 1
        return ai


def instrument_worker(wiring: Wiring) -> SchemaCounter:
    """Wrap the workers' LLM so schema failures are counted; returns the counter."""
    counter = SchemaCounter()
    worker = wiring.deps.literature_worker
    known = {tool_name(s) for s in worker.sources}
    worker.llm.llm = _CountingToolLLM(worker.llm.llm, known, counter)  # type: ignore[assignment]
    return counter


class NodeCost(BaseModel):
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    usd: float = 0.0


def cost_by_node(state: PlannerState) -> dict[str, NodeCost]:
    out: dict[str, NodeCost] = {}
    for c in state.get("llm_calls", []):
        n = out.setdefault(c.node, NodeCost())
        n.calls += 1
        n.tokens_in += c.tokens_in
        n.tokens_out += c.tokens_out
        n.usd += c.usd
    return out


class RunRecord(BaseModel):
    model: str
    idea_id: str
    outcome: str  # "ok" | "failed" | "skipped"
    error: str | None = None
    status: str | None = None  # RunStatus of the graph run
    verdict: str | None = None
    expected_verdict: str
    acceptable_verdicts: list[str]
    verdict_ok: bool = False
    cited_ids: list[str] = []
    expected_ids: list[str]
    expected_found: list[str] = []
    quotes_verified: int = 0
    quotes_failed: int = 0
    scored: bool = False
    schema_failures: int = 0
    tool_errors: int = 0
    tool_error_kinds: dict[str, int] = {}
    sources_ok: list[str] = []
    sources_failed: list[str] = []
    cost_usd: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    per_node: dict[str, NodeCost] = {}
    wall_s: float = 0.0


def _base(model: str, item: BenchmarkItem, outcome: str, error: str | None = None) -> RunRecord:
    return RunRecord(
        model=model,
        idea_id=item.id,
        outcome=outcome,
        error=error,
        expected_verdict=item.expected_verdict.value,
        acceptable_verdicts=[v.value for v in item.acceptable_verdicts],
        expected_ids=list(item.expected_ids),
    )


def record_from_state(
    model: str, item: BenchmarkItem, state: PlannerState, schema_failures: int, wall_s: float
) -> RunRecord:
    score = score_assessment(item, state.get("assessment"))
    errors = state.get("errors", [])
    lit = state.get("literature")
    calls = state.get("llm_calls", [])
    report = state.get("report")
    status = report.status if report is not None else state.get("status")
    rec = _base(model, item, "ok")
    return rec.model_copy(
        update={
            **score.model_dump(),
            "status": status.value if status is not None else None,
            "schema_failures": schema_failures,
            "tool_errors": len(errors),
            "tool_error_kinds": dict(Counter(e.kind for e in errors)),
            "sources_ok": [s.value for s in lit.sources_ok] if lit else [],
            "sources_failed": [s.value for s in lit.sources_failed] if lit else [],
            "cost_usd": sum(c.usd for c in calls),
            "tokens_in": sum(c.tokens_in for c in calls),
            "tokens_out": sum(c.tokens_out for c in calls),
            "per_node": cost_by_node(state),
            "wall_s": wall_s,
        }
    )


# --------------------------------------------------------------------------- setup checks


def run_settings(settings: Settings) -> Settings:
    """In-memory copy with planner.use_fallback_model forced off. Never written to disk."""
    planner = settings.planner.model_copy(update={"use_fallback_model": False})
    return settings.model_copy(update={"planner": planner})


def check_models(settings: Settings, models: Sequence[str]) -> list[str]:
    """Candidates deduplicated; refuses an empty list or a model without a price (the same
    rule the budget guard enforces, checked before any call). No price is ever added."""
    unique = list(dict.fromkeys(m.strip() for m in models if m.strip()))
    if not unique:
        raise BakeoffSetupError("no candidate models given")
    for m in unique:
        try:
            settings.models.price_for(m)
        except KeyError:
            raise BakeoffSetupError(f"models.prices has no entry for {m}; refusing") from None
    return unique


def check_budget(
    settings: Settings, n_models: int, n_ideas: int, budget_per_run: float, max_total: float
) -> None:
    cap = settings.planner.run_budget_usd
    if not 0 < budget_per_run <= cap:
        raise BakeoffSetupError(f"--budget-per-run must be in (0, {cap}] (planner.run_budget_usd)")
    if max_total <= 0:
        raise BakeoffSetupError("--max-total must be positive")
    worst = n_models * n_ideas * budget_per_run
    if round(worst * 1e6) > round(max_total * 1e6):  # micro-USD: 6 x 0.1 must fit 0.6
        raise BakeoffSetupError(
            f"{n_models} models x {n_ideas} ideas x ${budget_per_run:.2f} = ${worst:.2f} "
            f"exceeds --max-total ${max_total:.2f}"
        )


def check_out_dir(out: Path) -> None:
    resolved = out.resolve()
    if resolved == (PROJECT_ROOT / "benchmarks").resolve() or (
        (PROJECT_ROOT / "benchmarks").resolve() in resolved.parents
    ):
        raise BakeoffSetupError("--out must not be inside benchmarks/")


# --------------------------------------------------------------------------- the run loop


class WiringFactory(Protocol):
    def __call__(
        self, settings: Settings, model: str, checkpoint_path: Path
    ) -> tuple[Wiring, SchemaCounter]: ...


GraphRunner = Callable[[Wiring, PlannerState, str, str | None], Any]


def default_wiring_factory(sources: list[Source] | None) -> WiringFactory:
    """One infra per run; the candidate replaces the worker model only."""

    def make(settings: Settings, model: str, checkpoint_path: Path) -> tuple[Wiring, SchemaCounter]:
        retrieval = RetrievalDeps.from_settings(settings)
        wiring = build_graph_deps(
            settings,
            NullSink(),
            checkpoint_path,
            retrieval,
            sources=sources,
            worker_model=model,
        )
        try:
            return wiring, instrument_worker(wiring)
        except BaseException:
            wiring.close()
            raise

    return make


def slug(text: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-." else "_" for ch in text)


def run_one(
    settings: Settings,
    model: str,
    item: BenchmarkItem,
    budget: float,
    out: Path,
    wiring_factory: WiringFactory,
    graph_runner: GraphRunner,
    stamp: str,
) -> RunRecord:
    """One (model, idea) run. Any failure becomes a record with outcome "failed"."""
    run_id = f"bakeoff-{slug(model)}-{item.id}-{stamp}"
    started = time.monotonic()
    try:
        state = initial_state(settings, run_id=run_id, idea=agent_input(item), budget_usd=budget)
        wiring, counter = wiring_factory(settings, model, out / f"{run_id}.checkpoints.sqlite")
        result = graph_runner(wiring, state, run_id, "approve")  # closes the infra itself
        return record_from_state(model, item, result, counter.failures, time.monotonic() - started)
    except Exception as exc:  # recorded; the bake-off continues. Class name only, no details.
        logger.warning("run %s failed (%s)", run_id, type(exc).__name__)
        logger.debug("run failed", exc_info=True)
        rec = _base(model, item, "failed", type(exc).__name__)
        return rec.model_copy(update={"wall_s": time.monotonic() - started})


def run_bakeoff(
    settings: Settings,
    models: Sequence[str],
    items: Sequence[BenchmarkItem],
    *,
    budget_per_run: float,
    max_total: float,
    out: Path,
    wiring_factory: WiringFactory,
    graph_runner: GraphRunner,
    stamp: str | None = None,
) -> list[RunRecord]:
    """All (model, idea) runs, model by model. Before each run, stops if the measured cost
    so far plus one run's budget would exceed max_total; the rest are recorded as skipped.
    A run that raised has no measurable cost and is charged its full budget (worst case).
    Writes per-run JSON as it goes, and summary.json / summary.md at the end."""
    stamp = stamp or dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    cfg = run_settings(settings)
    records: list[RunRecord] = []
    spent = 0.0
    stopped = False
    critic_provider = provider(settings.models.critic)
    try:
        for model in models:
            if provider(model) == critic_provider:  # would fail every run: no paid call (D43)
                logger.warning("skipping %s: same provider as critic", model)
                print(f"skipped: {model}: same provider as critic ({settings.models.critic})")
                records += [_base(model, i, "skipped", SAME_PROVIDER) for i in items]
                continue
            for item in items:
                if stopped or round((spent + budget_per_run) * 1e6) > round(max_total * 1e6):
                    if not stopped:
                        logger.warning(
                            "stopping: spent $%.4f + $%.2f would exceed --max-total $%.2f",
                            spent,
                            budget_per_run,
                            max_total,
                        )
                    stopped = True
                    records.append(_base(model, item, "skipped", "max-total reached"))
                    continue
                rec = run_one(
                    cfg, model, item, budget_per_run, out, wiring_factory, graph_runner, stamp
                )
                spent += rec.cost_usd if rec.outcome == "ok" else budget_per_run
                records.append(rec)
                path = out / f"{slug(model)}__{item.id}.json"
                path.write_text(rec.model_dump_json(indent=2), encoding="utf-8")
    finally:
        write_summary(out, records, spent, max_total)
    return records


# --------------------------------------------------------------------------- summary


def summarize(records: Sequence[RunRecord]) -> list[dict[str, Any]]:
    """One row per model, over the runs that finished (skipped runs are not counted)."""
    rows: list[dict[str, Any]] = []
    for model in dict.fromkeys(r.model for r in records):
        mine = [r for r in records if r.model == model and r.outcome != "skipped"]
        ok = [r for r in mine if r.outcome == "ok"]
        n = len(mine)
        rows.append(
            {
                "model": model,
                "runs": n,
                "failed_runs": n - len(ok),
                "score": sum(r.scored for r in mine),
                "verdict_ok": sum(r.verdict_ok for r in mine),
                "expected_found": sum(bool(r.expected_found) for r in mine),
                "schema_failures": sum(r.schema_failures for r in mine),
                "tool_errors": sum(r.tool_errors for r in mine),
                "mean_cost_usd": (sum(r.cost_usd for r in ok) / len(ok)) if ok else None,
            }
        )
    return rows


def render_markdown(rows: Sequence[dict[str, Any]], spent: float, max_total: float) -> str:
    lines = [
        "| model | runs | score | verdict accuracy | expected found | schema failures "
        "| tool errors | mean cost (USD) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        n = r["runs"]
        cost = "-" if r["mean_cost_usd"] is None else f"{r['mean_cost_usd']:.4f}"
        failed = f" ({r['failed_runs']} failed)" if r["failed_runs"] else ""
        lines.append(
            f"| {r['model']} | {n}{failed} | {r['score']}/{n} | {r['verdict_ok']}/{n} "
            f"| {r['expected_found']}/{n} | {r['schema_failures']} | {r['tool_errors']} "
            f"| {cost} |"
        )
    lines.append("")
    lines.append(f"Measured total cost: ${spent:.4f} of --max-total ${max_total:.2f}.")
    lines.append("Costs are list price (no prompt-cache discount for anthropic/* models).")
    return "\n".join(lines) + "\n"


def write_summary(out: Path, records: Sequence[RunRecord], spent: float, max_total: float) -> None:
    rows = summarize(records)
    payload = {
        "spent_usd": spent,
        "max_total_usd": max_total,
        "models": rows,
        "runs": [r.model_dump(mode="json") for r in records],
    }
    (out / "summary.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (out / "summary.md").write_text(render_markdown(rows, spent, max_total), encoding="utf-8")


# --------------------------------------------------------------------------- CLI


SAME_PROVIDER = "skipped: same provider as critic"

DEFAULT_SOURCES = "local_kb,arxiv,openalex"  # no Semantic Scholar unless named (Chris, D38)


def parse_sources(value: str) -> list[Source] | None:
    """--sources: "all" -> None (all enabled sources), else the named subset (naming a disabled
    source raises SourceDisabledError at build)."""
    return None if value == "all" else [Source(n.strip()) for n in value.split(",")]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", required=True, help="comma-separated candidate worker models")
    parser.add_argument("--ideas", default="all", help="comma-separated dev ids (default all)")
    parser.add_argument("--budget-per-run", type=float, required=True, help="USD per run")
    parser.add_argument("--max-total", type=float, required=True, help="USD for the whole bake-off")
    parser.add_argument(
        "--sources",
        default=DEFAULT_SOURCES,
        help="comma-separated subset of local_kb,arxiv,semantic_scholar,openalex, or 'all' "
        f"(all enabled sources; default {DEFAULT_SOURCES}: Semantic Scholar only when named)",
    )
    parser.add_argument("--out", type=Path, default=None, help="default runs/bakeoff/<timestamp>/")
    return parser


def main() -> int:
    args = build_parser().parse_args()

    try:
        settings = get_settings()
        configure_logging(settings.logging.level)
        models = check_models(settings, args.models.split(","))
        by_id = {i.id: i for i in load_benchmark(BENCHMARK)}
        ids = list(by_id) if args.ideas == "all" else [i.strip() for i in args.ideas.split(",")]
        unknown = [i for i in ids if i not in by_id]
        if unknown:
            raise BakeoffSetupError(f"unknown idea ids {unknown}; known: {', '.join(by_id)}")
        items = [by_id[i] for i in ids]
        check_budget(settings, len(models), len(items), args.budget_per_run, args.max_total)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        out = args.out or OUT_ROOT / stamp
        check_out_dir(out)
        chosen = parse_sources(args.sources)
    except (
        BakeoffSetupError,
        ConfigError,
        LLMConfigError,
        LocalKBConfigError,
        ValidationError,
        ValueError,
    ) as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        return 2

    e2e = _load_e2e()
    print(f"bake-off: {len(models)} models x {len(items)} ideas, out {out}")
    try:
        records = run_bakeoff(
            settings,
            models,
            items,
            budget_per_run=args.budget_per_run,
            max_total=args.max_total,
            out=out,
            wiring_factory=default_wiring_factory(chosen),
            graph_runner=e2e.run_graph,
            stamp=stamp,
        )
    except KeyboardInterrupt:
        print("\ninterrupted; partial summary written")
        return 130
    print((out / "summary.md").read_text(encoding="utf-8"))
    return 0 if any(r.outcome == "ok" for r in records) else 1


if __name__ == "__main__":
    sys.exit(main())
