"""Worker model bake-off with REAL OpenRouter calls (costs money; run only with Chris's go).

    uv run python scripts/run_bakeoff.py --models <id>[,<id>...] --budget-per-run 0.10 \\
        --max-total 2.00 [--ideas dev-01,dev-02] [--sources local_kb,arxiv,openalex|all] \\
        [--out DIR] [--repeats N] [--model-param <model_id>:reasoning_effort=low] [--dry-run]

Runs the planner graph on the dev ideas (benchmarks/novelty/dev.yaml, read-only) --repeats
times per candidate worker model. The candidate replaces only the literature workers' model, in
memory; planner, judge and critic keep the configured models, planner.use_fallback_model is
forced off for every run (every LLMCall names the model that answered) and
config/settings.yaml is never written. Every candidate needs a price in models.prices.
Sources: default local_kb,arxiv,openalex (Semantic Scholar only when named; "all" = all
enabled sources).
--model-param (repeatable) sets a request parameter on that candidate's worker client only, in
memory (supported: reasoning_effort=low|medium|high, sent as OpenRouter reasoning.effort).
--dry-run checks models, prices, critic-provider clash, params and sources and prints the planned
run count and worst-case cost; it makes no LLM or network call.
Summary columns follow Chris's priority: schema validity, tool-call errors, expected paper
retrieved (in the merged literature, not the judge context), cost; then verdict accuracy and
judge-citation score.
A run whose judge node ran but produced no assessment (status failed: its output failed
validation or parsing after the retries) is a judge failure, not a worker failure: summary.md
counts it per model and leaves it out of the verdict-accuracy and judge-citation denominators.
--summarize-only DIR rebuilds summary.md / summary.json in DIR from the stored per-run JSON
records, with no model, graph or network call.
Gate 1 and Gate 2 are approved automatically. Writes one JSON per run, summary.json and
summary.md to runs/bakeoff/<timestamp>/ (git-ignored). Not part of the test suite.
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
import re
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol

from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ValidationError, model_validator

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
from mlsec_planner.contracts import (
    MergedLiterature,
    NoveltyAssessment,
    PlannerState,
    RunStatus,
    Source,
)
from mlsec_planner.events import NullSink
from mlsec_planner.llm import AttemptHooks, LLMConfigError
from mlsec_planner.retrieval.strategies import RetrievalDeps
from mlsec_planner.tools.sources.factory import is_enabled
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
        self.tool_calls = 0  # all worker tool calls seen (denominator of schema validity)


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
            self._counter.tool_calls += 1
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


def retrieved_expected(item: BenchmarkItem, literature: MergedLiterature | None) -> list[str]:
    """Expected ids found among the merged literature papers (paper_id or alt_ids). This is what
    the workers retrieved, before any cut for the judge context."""
    if literature is None:
        return []
    have = {normalize_paper_id(i) for p in literature.papers for i in (p.paper_id, *p.alt_ids)}
    return [e for e in item.expected_ids if normalize_paper_id(e) in have]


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
    repeat: int = 1  # 1-based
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
    expected_retrieved: list[str] = []  # expected ids in the merged literature (not judge context)
    schema_failures: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    tool_error_kinds: dict[str, int] = {}
    sources_ok: list[str] = []
    sources_failed: list[str] = []
    cost_usd: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    per_node: dict[str, NodeCost] = {}
    wall_s: float = 0.0
    # The judge node ran and produced no assessment (status failed): counted against the judge,
    # not the worker model. Records written before this field existed get it derived.
    judge_failed: bool = False

    @model_validator(mode="before")
    @classmethod
    def _derive_judge_failed(cls, data: Any) -> Any:
        if isinstance(data, dict) and "judge_failed" not in data:
            nodes = data.get("per_node") or {}
            data = {
                **data,
                "judge_failed": data.get("status") == "failed"
                and data.get("verdict") is None
                and "judge" in nodes,
            }
        return data


def _base(
    model: str, item: BenchmarkItem, outcome: str, error: str | None = None, repeat: int = 1
) -> RunRecord:
    return RunRecord(
        model=model,
        repeat=repeat,
        idea_id=item.id,
        outcome=outcome,
        error=error,
        expected_verdict=item.expected_verdict.value,
        acceptable_verdicts=[v.value for v in item.acceptable_verdicts],
        expected_ids=list(item.expected_ids),
    )


def record_from_state(
    model: str,
    item: BenchmarkItem,
    state: PlannerState,
    schema_failures: int,
    wall_s: float,
    tool_calls: int = 0,
    repeat: int = 1,
) -> RunRecord:
    score = score_assessment(item, state.get("assessment"))
    errors = state.get("errors", [])
    lit = state.get("literature")
    calls = state.get("llm_calls", [])
    report = state.get("report")
    status = report.status if report is not None else state.get("status")
    per_node = cost_by_node(state)
    judge_failed = (
        "judge" in per_node and state.get("assessment") is None and status == RunStatus.FAILED
    )
    rec = _base(model, item, "ok", repeat=repeat)
    return rec.model_copy(
        update={
            **score.model_dump(),
            "status": status.value if status is not None else None,
            "expected_retrieved": retrieved_expected(item, lit),
            "schema_failures": schema_failures,
            "tool_calls": tool_calls,
            "tool_errors": len(errors),
            "tool_error_kinds": dict(Counter(e.kind for e in errors)),
            "sources_ok": [s.value for s in lit.sources_ok] if lit else [],
            "sources_failed": [s.value for s in lit.sources_failed] if lit else [],
            "cost_usd": sum(c.usd for c in calls),
            "tokens_in": sum(c.tokens_in for c in calls),
            "tokens_out": sum(c.tokens_out for c in calls),
            "per_node": per_node,
            "wall_s": wall_s,
            "judge_failed": judge_failed,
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
    missing = [m for m in unique if m not in settings.models.prices]
    if missing:
        raise BakeoffSetupError(
            f"missing price: models.prices has no entry for {', '.join(missing)}. Add the dated "
            "list price(s) to config/settings.yaml, then retry. Nothing was run."
        )
    return unique


def check_budget(
    settings: Settings,
    n_models: int,
    n_ideas: int,
    budget_per_run: float,
    max_total: float,
    repeats: int = 1,
) -> str | None:
    """Validates the parameters (raises BakeoffSetupError). The all-runs worst case no longer
    refuses (D47): when it exceeds --max-total the returned text is a warning, because the cap
    is enforced before each (repeat, idea) block instead."""
    cap = settings.planner.run_budget_usd
    if not 0 < budget_per_run <= cap:
        raise BakeoffSetupError(f"--budget-per-run must be in (0, {cap}] (planner.run_budget_usd)")
    if max_total <= 0:
        raise BakeoffSetupError("--max-total must be positive")
    if repeats < 1:
        raise BakeoffSetupError("--repeats must be at least 1")
    worst = n_models * n_ideas * repeats * budget_per_run
    if round(worst * 1e6) > round(max_total * 1e6):  # micro-USD: 6 x 0.1 must fit 0.6
        return (
            f"{n_models} models x {n_ideas} ideas x {repeats} repeats x ${budget_per_run:.2f} "
            f"= ${worst:.2f} exceeds --max-total ${max_total:.2f}; the bake-off will stop "
            "before the first idea block that no longer fits"
        )
    return None


def check_out_dir(out: Path) -> None:
    resolved = out.resolve()
    if resolved == (PROJECT_ROOT / "benchmarks").resolve() or (
        (PROJECT_ROOT / "benchmarks").resolve() in resolved.parents
    ):
        raise BakeoffSetupError("--out must not be inside benchmarks/")


# --------------------------------------------------------------------------- model params

# key -> allowed values. Only reasoning_effort is supported; it goes out as OpenRouter's
# `reasoning: {"effort": <value>}` request field through the ChatOpenAI client's extra_body.
SUPPORTED_PARAMS: dict[str, frozenset[str]] = {
    "reasoning_effort": frozenset({"low", "medium", "high"})
}
_PARAM_RE = re.compile(r"^(?P<model>.+):(?P<key>[^:=]+)=(?P<value>.+)$")

ModelParams = dict[str, dict[str, str]]  # model id -> {key: value}


def parse_model_params(specs: Sequence[str], models: Sequence[str]) -> ModelParams:
    """--model-param values `<model_id>:<key>=<value>`. Unknown key, bad value, bad syntax or a
    model that is not a candidate raises BakeoffSetupError (before any run)."""
    out: ModelParams = {}
    for spec in specs:
        m = _PARAM_RE.match(spec.strip())
        if m is None:
            raise BakeoffSetupError(f"--model-param {spec!r}: expected <model_id>:<key>=<value>")
        model, key, value = m["model"], m["key"].strip(), m["value"].strip()
        if model not in models:
            raise BakeoffSetupError(f"--model-param {spec!r}: {model} is not in --models")
        if key not in SUPPORTED_PARAMS:
            raise BakeoffSetupError(
                f"--model-param {spec!r}: unknown key {key!r}; "
                f"supported: {', '.join(sorted(SUPPORTED_PARAMS))}"
            )
        if value not in SUPPORTED_PARAMS[key]:
            raise BakeoffSetupError(
                f"--model-param {spec!r}: {key} must be one of "
                f"{', '.join(sorted(SUPPORTED_PARAMS[key]))}"
            )
        out.setdefault(model, {})[key] = value
    return out


def _chat_openai(runnable: Any) -> ChatOpenAI:
    """The ChatOpenAI inside a tool-bound / fallback-wrapped runnable."""
    node: Any = runnable
    for _ in range(5):
        if isinstance(node, ChatOpenAI):
            return node
        node = getattr(node, "bound", None) or getattr(node, "runnable", None)
        if node is None:
            break
    raise BakeoffSetupError("cannot apply --model-param: worker client is not a ChatOpenAI")


def apply_model_params(tool_llm: Any, params: dict[str, str]) -> None:
    """Set request parameters on the worker's ChatOpenAI, in memory. `tool_llm` is the
    ChatToolCallingLLM of the worker client. settings.yaml is never touched."""
    if not params:
        return
    model: Runnable[Any, Any] = tool_llm._model
    chat = _chat_openai(model)
    extra = dict(chat.extra_body or {})
    if "reasoning_effort" in params:
        extra["reasoning"] = {"effort": params["reasoning_effort"]}
    chat.extra_body = extra


# --------------------------------------------------------------------------- the run loop


class WiringFactory(Protocol):
    def __call__(
        self, settings: Settings, model: str, checkpoint_path: Path
    ) -> tuple[Wiring, SchemaCounter]: ...


GraphRunner = Callable[[Wiring, PlannerState, str, str | None], Any]


def default_wiring_factory(
    sources: list[Source] | None, model_params: ModelParams | None = None
) -> WiringFactory:
    """One infra per run; the candidate replaces the worker model only (and gets its
    --model-param values, in memory)."""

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
            apply_model_params(
                wiring.deps.literature_worker.llm.llm, (model_params or {}).get(model, {})
            )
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
    repeat: int = 1,
) -> RunRecord:
    """One (model, idea, repeat) run. Any failure becomes a record with outcome "failed"."""
    run_id = f"bakeoff-{slug(model)}-{item.id}-r{repeat}-{stamp}"
    started = time.monotonic()
    try:
        state = initial_state(settings, run_id=run_id, idea=agent_input(item), budget_usd=budget)
        wiring, counter = wiring_factory(settings, model, out / f"{run_id}.checkpoints.sqlite")
        result = graph_runner(wiring, state, run_id, "approve")  # closes the infra itself
        return record_from_state(
            model,
            item,
            result,
            counter.failures,
            time.monotonic() - started,
            tool_calls=counter.tool_calls,
            repeat=repeat,
        )
    except Exception as exc:  # recorded; the bake-off continues. Class name only, no details.
        logger.warning("run %s failed (%s)", run_id, type(exc).__name__)
        logger.debug("run failed", exc_info=True)
        rec = _base(model, item, "failed", type(exc).__name__, repeat)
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
    repeats: int = 1,
) -> list[RunRecord]:
    """Repeat-major rounds; within a round idea by idea, the active models innermost (D47).
    Before each (repeat, idea) block, stops the whole bake-off if the measured cost so far plus
    n_active x budget_per_run would exceed max_total (micro-USD); inside a block there is no
    stop, so every model has the same completed (idea, repeat) set. Blocks not run are recorded
    as skipped. A run that raised is charged its full budget. Models with the critic's
    provider are skipped before any call and excluded from the block cost.
    Writes per-run JSON as it goes, and summary.json / summary.md at the end."""
    stamp = stamp or dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    cfg = run_settings(settings)
    records: list[RunRecord] = []
    spent = 0.0
    critic_provider = provider(settings.models.critic)
    active: list[str] = []
    for model in models:
        if provider(model) == critic_provider:  # would fail every run: no paid call (D43)
            logger.warning("skipping %s: same provider as critic", model)
            print(f"skipped: {model}: same provider as critic ({settings.models.critic})")
            records += [
                _base(model, i, "skipped", SAME_PROVIDER, r)
                for i, r in itertools.product(items, range(1, repeats + 1))
            ]
        else:
            active.append(model)
    block_cost = len(active) * budget_per_run
    blocks_run = 0
    stop_reason = "done"
    try:
        blocks = list(itertools.product(range(1, repeats + 1), items))
        for repeat, item in blocks:
            if not active:
                break
            if round((spent + block_cost) * 1e6) > round(max_total * 1e6):
                stop_reason = "cap"
                logger.warning(
                    "stopping before %s r%d: spent $%.4f + block $%.2f would exceed "
                    "--max-total $%.2f",
                    item.id,
                    repeat,
                    spent,
                    block_cost,
                    max_total,
                )
                break
            for model in active:
                rec = run_one(
                    cfg,
                    model,
                    item,
                    budget_per_run,
                    out,
                    wiring_factory,
                    graph_runner,
                    stamp,
                    repeat,
                )
                spent += rec.cost_usd if rec.outcome == "ok" else budget_per_run
                records.append(rec)
                path = out / f"{slug(model)}__{item.id}__r{repeat}.json"
                path.write_text(rec.model_dump_json(indent=2), encoding="utf-8")
            blocks_run += 1
        for repeat, item in blocks[blocks_run:] if active else []:
            records += [_base(m, item, "skipped", "max-total reached", repeat) for m in active]
    finally:
        stats = BlockStats(
            n_ideas=len(items),
            repeats=repeats,
            blocks_run=blocks_run,
            stop_reason=stop_reason,
            active_models=active,
            equal_sets=_equal_completed_sets(records, active),
        )
        write_summary(out, records, spent, max_total, stats)
    assert stats.equal_sets, "models completed different (idea, repeat) sets"
    return records


class BlockStats(BaseModel):
    n_ideas: int
    repeats: int
    blocks_run: int
    stop_reason: str  # "cap" or "done"
    active_models: list[str]
    equal_sets: bool

    @property
    def complete_rounds(self) -> int:
        return self.blocks_run // self.n_ideas if self.n_ideas else 0

    @property
    def partial_blocks(self) -> int:
        return self.blocks_run % self.n_ideas if self.n_ideas else 0


def completed_sets(records: Sequence[RunRecord], models: Sequence[str]) -> dict[str, set[Any]]:
    return {
        m: {(r.idea_id, r.repeat) for r in records if r.model == m and r.outcome != "skipped"}
        for m in models
    }


def _equal_completed_sets(records: Sequence[RunRecord], models: Sequence[str]) -> bool:
    sets = list(completed_sets(records, models).values())
    return all(s == sets[0] for s in sets)


# --------------------------------------------------------------------------- summary


def _rate(num: int, den: int) -> float | None:
    return num / den if den else None


def summarize(records: Sequence[RunRecord]) -> list[dict[str, Any]]:
    """One row per model, aggregated over its runs that finished (skipped runs not counted;
    repeats are separate runs; judge failures are counted per model and leave the verdict and
    score denominators). Keys follow Chris's priority: schema validity, tool-call
    errors, expected paper retrieved in the literature, cost; then verdict and score."""
    rows: list[dict[str, Any]] = []
    for model in dict.fromkeys(r.model for r in records):
        mine = [r for r in records if r.model == model and r.outcome != "skipped"]
        ok = [r for r in mine if r.outcome == "ok"]
        n = len(mine)
        with_expected = [r for r in ok if r.expected_ids]
        costs = [r.cost_usd for r in ok]
        errs = [r.tool_errors for r in ok]
        judge_failures = sum(r.judge_failed for r in mine)
        calls = sum(r.tool_calls for r in ok)
        failures = sum(r.schema_failures for r in ok)
        rows.append(
            {
                "model": model,
                "runs": n,
                "failed_runs": n - len(ok),
                "schema_failures": failures,
                "tool_calls": calls,
                "schema_failure_rate": _rate(failures, calls),
                "tool_errors": sum(errs),
                "tool_errors_min": min(errs) if errs else None,
                "tool_errors_max": max(errs) if errs else None,
                "expected_retrieved": sum(bool(r.expected_retrieved) for r in with_expected),
                "expected_retrieved_n": len(with_expected),
                "mean_cost_usd": (sum(costs) / len(costs)) if costs else None,
                "max_cost_usd": max(costs) if costs else None,
                "total_cost_usd": sum(costs),
                "judge_failures": judge_failures,
                "judged_n": n - judge_failures,  # denominator of verdict accuracy and score
                "verdict_ok": sum(r.verdict_ok for r in mine if not r.judge_failed),
                "score": sum(r.scored for r in mine if not r.judge_failed),
                # kept for older readers: judge-citation based, not the retrieval metric
                "expected_found": sum(bool(r.expected_found) for r in mine),
            }
        )
    return rows


def _usd(value: float | None) -> str:
    return "-" if value is None else f"{value:.4f}"


def render_markdown(
    rows: Sequence[dict[str, Any]],
    spent: float,
    max_total: float,
    stats: BlockStats | None = None,
) -> str:
    lines = [
        "| model | runs | schema failures / tool calls | tool errors (total, min-max) "
        "| expected retrieved (literature) | mean cost / max / total (USD) "
        "| judge failures | verdict accuracy (n) | judge-citation score (n) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        n = r["runs"]
        failed = f" ({r['failed_runs']} failed)" if r["failed_runs"] else ""
        rate = r["schema_failure_rate"]
        rate_txt = "" if rate is None else f" = {rate:.1%}"
        errs = (
            f"{r['tool_errors']} ({r['tool_errors_min']}-{r['tool_errors_max']})"
            if r["tool_errors_min"] is not None
            else "-"
        )
        lines.append(
            f"| {r['model']} | {n}{failed} "
            f"| {r['schema_failures']}/{r['tool_calls']}{rate_txt} | {errs} "
            f"| {r['expected_retrieved']}/{r['expected_retrieved_n']} "
            f"| {_usd(r['mean_cost_usd'])} / {_usd(r['max_cost_usd'])} "
            f"/ {_usd(r['total_cost_usd'])} "
            f"| {r['judge_failures']} "
            f"| {r['verdict_ok']}/{r['judged_n']} | {r['score']}/{r['judged_n']} |"
        )
    lines.append("")
    lines.append(
        "Expected retrieved counts runs where an expected paper is in the merged literature "
        "(items without expected ids are left out; n is shown). Score = verdict acceptable and "
        "an expected paper cited with a verified quote. Judge failures (the judge ran but its "
        "output failed validation after the retries) are not worker failures: verdict accuracy "
        "and score use n = runs minus judge failures; the other columns count all runs."
    )
    lines.append(f"Measured total cost: ${spent:.4f} of --max-total ${max_total:.2f}.")
    lines.append("Costs are list price (no prompt-cache discount for anthropic/* models).")
    if stats is not None:
        lines.append(
            f"Complete rounds: {stats.complete_rounds} of {stats.repeats}; idea blocks run: "
            f"{stats.blocks_run} of {stats.n_ideas * stats.repeats} "
            f"({stats.partial_blocks} in the last partial round). "
            f"Stop reason: {stats.stop_reason}."
        )
        lines.append(
            "Completed (idea, repeat) sets are equal for every model: "
            f"{'yes' if stats.equal_sets else 'NO'}."
        )
    return "\n".join(lines) + "\n"


def write_summary(
    out: Path,
    records: Sequence[RunRecord],
    spent: float,
    max_total: float,
    stats: BlockStats | None = None,
) -> None:
    rows = summarize(records)
    payload = {
        "blocks": None
        if stats is None
        else {
            "complete_rounds": stats.complete_rounds,
            "blocks_run": stats.blocks_run,
            "blocks_planned": stats.n_ideas * stats.repeats,
            "blocks_in_last_partial_round": stats.partial_blocks,
            "stop_reason": stats.stop_reason,
            "equal_completed_sets": stats.equal_sets,
        },
        "spent_usd": spent,
        "max_total_usd": max_total,
        "models": rows,
        "runs": [r.model_dump(mode="json") for r in records],
    }
    (out / "summary.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (out / "summary.md").write_text(
        render_markdown(rows, spent, max_total, stats), encoding="utf-8"
    )


def summarize_only(directory: Path) -> list[RunRecord]:
    """Rebuild summary.md / summary.json in `directory` from its stored per-run JSON records
    (`<model>__<idea>__r<n>.json`); no model, graph or network call. Spent, cap and block
    stats come from an existing summary.json when there is one, else spent is the sum of the
    run costs and the cap is not known (shown as the spent total). Records written before the
    judge_failed field get it derived (RunRecord)."""
    if not directory.is_dir():
        raise BakeoffSetupError(f"--summarize-only: {directory} is not a directory")
    records: list[RunRecord] = []
    for path in sorted(directory.glob("*__*__r*.json")):
        try:
            records.append(RunRecord.model_validate_json(path.read_text(encoding="utf-8")))
        except (OSError, ValidationError) as exc:
            raise BakeoffSetupError(f"--summarize-only: cannot read record {path.name}") from exc
    if not records:
        raise BakeoffSetupError(f"--summarize-only: no per-run JSON records in {directory}")
    old: dict[str, Any] = {}
    with contextlib.suppress(OSError, json.JSONDecodeError):
        old = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    spent = float(old.get("spent_usd", sum(r.cost_usd for r in records if r.outcome == "ok")))
    max_total = float(old.get("max_total_usd", spent))
    blocks = old.get("blocks")
    stats = None
    if isinstance(blocks, dict):
        active = list(dict.fromkeys(r.model for r in records if r.outcome != "skipped"))
        stats = BlockStats(
            n_ideas=len({r.idea_id for r in records}),
            repeats=max(r.repeat for r in records),
            blocks_run=int(blocks.get("blocks_run", 0)),
            stop_reason=str(blocks.get("stop_reason", "done")),
            active_models=active,
            equal_sets=_equal_completed_sets(records, active),
        )
    write_summary(directory, records, spent, max_total, stats)
    return records


# --------------------------------------------------------------------------- CLI


SAME_PROVIDER = "skipped: same provider as critic"

DEFAULT_SOURCES = "local_kb,arxiv,openalex"  # no Semantic Scholar unless named (Chris, D38)


def parse_sources(value: str) -> list[Source] | None:
    """--sources: "all" -> None (all enabled sources), else the named subset (naming a disabled
    source raises SourceDisabledError at build)."""
    return None if value == "all" else [Source(n.strip()) for n in value.split(",")]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--summarize-only",
        type=Path,
        default=None,
        metavar="DIR",
        help="rebuild summary.md / summary.json in DIR from its per-run JSON records; no calls "
        "(the options below are then not needed)",
    )
    parser.add_argument("--models", help="comma-separated candidate worker models (required)")
    parser.add_argument("--ideas", default="all", help="comma-separated dev ids (default all)")
    parser.add_argument("--budget-per-run", type=float, help="USD per run (required)")
    parser.add_argument("--max-total", type=float, help="USD for the whole bake-off (required)")
    parser.add_argument(
        "--sources",
        default=DEFAULT_SOURCES,
        help="comma-separated subset of local_kb,arxiv,semantic_scholar,openalex, or 'all' "
        f"(all enabled sources; default {DEFAULT_SOURCES}: Semantic Scholar only when named)",
    )
    parser.add_argument("--out", type=Path, default=None, help="default runs/bakeoff/<timestamp>/")
    parser.add_argument("--repeats", type=int, default=1, help="runs per (model, idea), default 1")
    parser.add_argument(
        "--model-param",
        action="append",
        default=[],
        metavar="MODEL:KEY=VALUE",
        help="request parameter for one candidate's worker client, in memory only "
        f"(repeatable; keys: {', '.join(SUPPORTED_PARAMS)}), e.g. "
        "openai/gpt-5.4-nano-20260317:reasoning_effort=low",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="validate everything and print the planned runs and worst-case cost; no calls",
    )
    return parser


class Plan(BaseModel):
    models: list[str]
    skipped_models: list[str]  # same provider as the critic: never run
    ideas: list[str]
    repeats: int
    runs: int
    worst_case_usd: float
    max_total: float
    budget_per_run: float
    sources: list[str]
    model_params: dict[str, dict[str, str]]
    warning: str | None = None
    blocks: int = 0
    block_worst_case_usd: float = 0.0
    blocks_fit: int = 0


def check_sources(settings: Settings, chosen: list[Source] | None) -> list[Source]:
    """The sources a run would use; a disabled one named explicitly is refused here."""
    enabled = [s for s in Source if is_enabled(settings, s)]
    if chosen is None:
        return enabled
    off = [s.value for s in chosen if s not in enabled]
    if off:
        raise BakeoffSetupError(
            f"source(s) {', '.join(off)} disabled in config/settings.yaml "
            "(sources.<name>.enabled: false); enable them there or leave them out"
        )
    return chosen


def make_plan(settings: Settings, args: argparse.Namespace, items: Sequence[BenchmarkItem]) -> Plan:
    """Every pre-run check, no LLM or network call. Raises BakeoffSetupError / ConfigError."""
    models = check_models(settings, args.models.split(","))
    params = parse_model_params(args.model_param, models)
    warning = check_budget(
        settings, len(models), len(items), args.budget_per_run, args.max_total, args.repeats
    )
    sources = check_sources(settings, parse_sources(args.sources))
    critic = provider(settings.models.critic)
    skipped = [m for m in models if provider(m) == critic]
    n_active = len(models) - len(skipped)
    runs = n_active * len(items) * args.repeats
    blocks = len(items) * args.repeats if n_active else 0
    block_micro = round(n_active * args.budget_per_run * 1e6)
    fit = min(blocks, round(args.max_total * 1e6) // block_micro) if block_micro else 0
    return Plan(
        models=models,
        skipped_models=skipped,
        ideas=[i.id for i in items],
        repeats=args.repeats,
        runs=runs,
        worst_case_usd=round(runs * args.budget_per_run, 6),
        max_total=args.max_total,
        budget_per_run=args.budget_per_run,
        sources=[s.value for s in sources],
        model_params=params,
        warning=warning,
        blocks=blocks,
        block_worst_case_usd=block_micro / 1e6,
        blocks_fit=fit,
    )


def print_plan(plan: Plan) -> None:
    print("dry run: nothing is called, nothing is written")
    print(f"models: {', '.join(m for m in plan.models if m not in plan.skipped_models)}")
    for m in plan.skipped_models:
        print(f"  skipped: {m} (same provider as critic)")
    for m, p in plan.model_params.items():
        print(f"  params for {m}: {p}")
    print(f"ideas: {len(plan.ideas)} ({', '.join(plan.ideas)}); repeats: {plan.repeats}")
    print(f"sources: {', '.join(plan.sources)}")
    print(
        f"planned runs: {plan.runs}; worst case ${plan.worst_case_usd:.2f} "
        f"({plan.runs} x ${plan.budget_per_run:.2f}); --max-total ${plan.max_total:.2f}"
    )
    active = [m for m in plan.models if m not in plan.skipped_models]
    print(
        "order: repeat-major rounds; within a round idea by idea, models innermost "
        f"({', '.join(active)} per idea)"
    )
    print(
        f"blocks (repeat, idea): {plan.blocks}; per-block worst case "
        f"${plan.block_worst_case_usd:.2f}; blocks that fit under the cap at worst case: "
        f"{plan.blocks_fit} of {plan.blocks}"
    )
    if plan.warning:
        print(f"warning: {plan.warning}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.summarize_only is not None:
        try:
            summarize_only(args.summarize_only)
        except BakeoffSetupError as exc:
            print(f"Setup failed: {exc}", file=sys.stderr)
            return 2
        print((args.summarize_only / "summary.md").read_text(encoding="utf-8"))
        return 0
    missing = [
        f"--{n.replace('_', '-')}"
        for n in ("models", "budget_per_run", "max_total")
        if getattr(args, n) is None
    ]
    if missing:
        parser.error(f"the following arguments are required: {', '.join(missing)}")

    try:
        settings = get_settings()
        configure_logging(settings.logging.level)
        by_id = {i.id: i for i in load_benchmark(BENCHMARK)}
        ids = list(by_id) if args.ideas == "all" else [i.strip() for i in args.ideas.split(",")]
        unknown = [i for i in ids if i not in by_id]
        if unknown:
            raise BakeoffSetupError(f"unknown idea ids {unknown}; known: {', '.join(by_id)}")
        items = [by_id[i] for i in ids]
        plan = make_plan(settings, args, items)
        models = plan.models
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

    if args.dry_run:
        print_plan(plan)
        return 0

    if plan.warning:
        print(f"warning: {plan.warning}", file=sys.stderr)
    e2e = _load_e2e()
    print(
        f"bake-off: {len(models)} models x {len(items)} ideas x {args.repeats} repeats, out {out}"
    )
    try:
        records = run_bakeoff(
            settings,
            models,
            items,
            budget_per_run=args.budget_per_run,
            max_total=args.max_total,
            out=out,
            wiring_factory=default_wiring_factory(chosen, plan.model_params),
            graph_runner=functools.partial(e2e.run_graph, auto_gate2="approve"),
            stamp=stamp,
            repeats=args.repeats,
        )
    except KeyboardInterrupt:
        print("\ninterrupted; partial summary written")
        return 130
    print((out / "summary.md").read_text(encoding="utf-8"))
    return 0 if any(r.outcome == "ok" for r in records) else 1


if __name__ == "__main__":
    sys.exit(main())
