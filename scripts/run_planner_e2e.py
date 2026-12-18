"""End-to-end smoke run of the research planner with REAL OpenRouter calls (costs money).

    uv run python scripts/run_planner_e2e.py --idea-id dev-01 --budget 0.10 \\
        [--auto-gate1 approve] [--auto-gate2 approve] [--sources local_kb,arxiv,openalex|all]

Planner -> Gate 1 -> literature workers (local KB, arXiv, Semantic Scholar, OpenAlex; built
once, shared by all workers; --sources picks a subset, default local_kb,arxiv,openalex:
Semantic Scholar is left out unless named, "all" means all enabled sources) -> merge -> judge ->
(designer -> critic -> Gate 2 when planner.design_enabled) -> writer, with
the models from config/settings.yaml. The idea comes from benchmarks/novelty/dev.yaml via
agent_input() (idea only, never notes or labels). Gate 1 is answered on the terminal, or
automatically with --auto-gate1 approve (= continue at every Gate 1). Gate 2 likewise, with
--auto-gate2 approve (revise is never automated).

Prints the plan, retrieved vs judged paper ids, verdict with quotes and the quote check,
failed sources and the total cost from the LLMCalls; writes the full state as JSON to
runs/e2e/<timestamp>.json and .md (checkpoints next to it). Langfuse trace when tracing is on
(src/mlsec_planner/tracing.py), unless --no-trace. Not part of the test suite.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from mlsec_planner.agent.planner import llm_client
from mlsec_planner.agent.planner.auto_gates import approve_decision, drive_graph
from mlsec_planner.agent.planner.builder import build_graph, initial_state
from mlsec_planner.agent.planner.report_markdown import render_report_markdown
from mlsec_planner.agent.planner.run_summary import design_summary
from mlsec_planner.agent.planner.wiring import Wiring, build_graph_deps
from mlsec_planner.benchmark.novelty import agent_input, load_benchmark
from mlsec_planner.config import PROJECT_ROOT, ConfigError, configure_logging, get_settings
from mlsec_planner.contracts import (
    Gate1Decision,
    Gate1Request,
    Gate2Decision,
    Gate2Request,
    NoveltyAssessment,
    PlannerState,
    ResearchReport,
    RunStatus,
    Source,
)
from mlsec_planner.llm import LLMConfigError, open_run_store
from mlsec_planner.llm_replay import RunReplayStore, StagedReplayStore, commit_staged
from mlsec_planner.retrieval.strategies import RetrievalDeps
from mlsec_planner.tools.sources.local_kb import LocalKBConfigError
from mlsec_planner.tracing import RunTracer, make_run_tracer

logger = logging.getLogger("run_planner_e2e")

BENCHMARK = PROJECT_ROOT / "benchmarks" / "novelty" / "dev.yaml"
OUT_DIR = PROJECT_ROOT / "runs" / "e2e"


class PrintSink:
    """EventSink that prints one line per step (scripts may print; core never does)."""

    def step_started(self, step_id: str, name: str, input: Any) -> None:
        print(f"  -> {step_id}")

    def step_finished(
        self, step_id: str, output: Any, metadata: dict[str, Any] | None = None
    ) -> None:
        print(f"  <- {step_id} {json.dumps(metadata or {}, default=str)}")

    def tool_result(self, name: str, args: dict[str, Any], result: Any) -> None:
        print(f"     {name}({args.get('query')!r}) -> {json.dumps(result, default=_json)}")

    def token(self, text: str) -> None:
        pass

    def answer_ready(self, answer: Any, verifying: bool) -> None:
        pass


class FailureCollector(logging.Handler):
    """Collects the root-cause warning of every failed LLM node (llm_client.guarded_node_call
    logs it; the state has no field for it). Same text as the warning, API keys redacted."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.failures: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.failures.append(llm_client.redact_secrets(record.getMessage()))


def state_output(final: PlannerState, failures: list[str]) -> dict[str, Any]:
    """The dict written as the state JSON: the final state plus `failures` and
    `dimension_conflict` (the verdict / uncovered_dimension conflict that survived the judge
    retry, recomputed from the assessment; None if there is none or no assessment) and
    `design_summary` (design status, template, config validity, critic checks, O3 status and
    finding count, revisions, Gate 2 reached)."""
    assessment = final.get("assessment")
    conflict = assessment.judgement.dimension_conflict() if assessment is not None else None
    return {
        **dict(final),
        "failures": failures,
        "dimension_conflict": conflict,
        "design_summary": design_summary(final).model_dump(mode="json"),
    }


def show_failures(failures: list[str]) -> None:
    if failures:
        print("\n=== Failures ===")
        for line in failures:
            print(f"  {line}")


def _json(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, set | frozenset):
        return sorted(value)
    return str(value)


def build_wiring(
    settings: Any,
    checkpoint_path: Path,
    sources: list[Source] | None = None,
    replay_store: StagedReplayStore | RunReplayStore | None = None,
) -> Wiring:
    """`sources` (None: all enabled sources), built once and shared by the workers.
    `replay_store`: the run's staging buffer in record mode (None otherwise)."""
    retrieval = RetrievalDeps.from_settings(settings)
    return build_graph_deps(
        settings,
        PrintSink(),
        checkpoint_path,
        retrieval,
        sources=sources,
        replay_store=replay_store,
    )


def run_graph(
    wiring: Wiring,
    state: PlannerState,
    run_id: str,
    auto_gate1: str | None,
    auto_gate2: str | None = None,
    tracer: RunTracer | None = None,
) -> Any:
    """Invoke the graph, answering Gate 1 and Gate 2 (automatically with "approve", else on the
    terminal); closes the source infra and checkpoints always."""
    graph = build_graph(wiring.deps)
    config: dict[str, Any] = {"configurable": {"thread_id": run_id}}
    if tracer is not None:
        config = tracer.run_config(config, run_id)

    def answer(request: Gate1Request | Gate2Request) -> Any:
        if isinstance(request, Gate2Request):
            return ask_gate2(request, auto_gate2)
        return ask_gate1(request, auto_gate1)

    try:
        return drive_graph(graph, state, config, answer)
    finally:
        wiring.close()
        if tracer is not None:
            tracer.flush()


def show_gate1(request: Gate1Request) -> None:
    plan = request.plan
    print("\n=== Gate 1 ===")
    if request.error:
        print(f"!! {request.error}")
    print(f"idea (pivot {plan.pivot}, {request.pivots_left} pivots left): {plan.idea}")
    print(f"restated: {plan.plan.restated_idea}")
    print(f"topic: {plan.plan.topic}   key terms: {', '.join(plan.plan.key_terms)}")
    for q in plan.plan.sub_questions:
        print(f"  {q.id}: {q.question}")
        for s in q.search_queries:
            print(f"      search: {s}")
    if plan.avoid_paper_ids:
        print(f"avoid: {', '.join(plan.avoid_paper_ids)}")
    if request.assessment is not None:
        print(f"verdict so far: {request.assessment.label}")


def ask_gate1(request: Gate1Request, auto: str | None) -> Gate1Decision | dict[str, Any]:
    show_gate1(request)
    if auto == "approve":
        print("[auto] continue")
        return Gate1Decision(action="continue")
    while True:
        choice = input("[c]ontinue / [r]efine / [s]top? ").strip().lower()[:1]
        if choice == "c":
            return {"action": "continue"}
        if choice == "s":
            return {"action": "stop"}
        if choice == "r":
            return {"action": "refine", "refined_idea": input("refined idea: ").strip()}


def show_gate2(request: Gate2Request) -> None:
    print("\n=== Gate 2 ===")
    if request.error:
        print(f"!! {request.error}")
    design = request.design
    print(f"design revision {design.revision} ({request.revisions_left} revisions left)")
    print(f"template: {design.template or '-'}   config: {'yes' if design.config else 'no'}")
    for finding in request.critic.findings:
        print(f"  critic {finding.severity} {finding.check.value}: {finding.message}")
    print(f"O3 overclaim check: {request.critic.overclaim_status}")


def ask_gate2(request: Gate2Request, auto: str | None) -> Gate2Decision | dict[str, Any]:
    show_gate2(request)
    if auto == "approve":
        print("[auto] approve")
        return approve_decision(request)
    while True:
        choice = input("[a]pprove / [r]evise / [s]top? ").strip().lower()[:1]
        if choice == "a":
            return {"action": "approve"}
        if choice == "s":
            return {"action": "stop"}
        if choice == "r":
            return {"action": "revise", "feedback": input("feedback: ").strip()}


def show_assessment(state: PlannerState) -> None:
    literature, context = state.get("literature"), state.get("judge_context")
    print("\n=== Literature ===")
    retrieved = [p.paper_id for p in literature.papers] if literature else []
    judged = [p.paper_id for p in context.papers] if context else []
    print(f"retrieved ({len(retrieved)}): {', '.join(retrieved) or '-'}")
    print(f"judged    ({len(judged)}): {', '.join(judged) or '-'}")
    if literature is not None:
        print(f"sources ok: {[s.value for s in literature.sources_ok]}")
        print(f"sources failed: {[s.value for s in literature.sources_failed]}")
    for e in state.get("errors", []):
        print(f"  error: {e.source.value} {e.kind} (query {e.query!r})")

    a: NoveltyAssessment | None = state.get("assessment")
    print("\n=== Verdict ===")
    if a is None:
        print("no assessment (phase skipped or failed)")
        return
    print(a.label)
    print(f"confidence: {a.confidence} (LLM: {a.judgement.confidence})")
    print(f"judge retries: {a.judge_retries}")
    print(f"uncovered dimension: {a.judgement.uncovered_dimension}")
    conflict = a.judgement.dimension_conflict()
    if conflict:
        print(f"WARNING dimension conflict after retry: {conflict}")
    failed = {(q.passage_id, q.quote) for q in a.failed_quotes}
    for cw in a.judgement.closest_work:
        print(f"  {cw.paper_id}: overlap: {cw.overlap}")
        print(f"      difference: {cw.difference}")
        for q in cw.quotes:
            ok = "MATCH   " if (q.passage_id, q.quote) not in failed else "NO MATCH"
            print(f'      [{ok}] {q.passage_id}: "{q.quote}"')
    print(f"reasoning: {a.judgement.reasoning}")
    for g in a.judgement.open_gaps:
        print(f"  gap: {g}")


DEFAULT_SOURCES = "local_kb,arxiv,openalex"  # no Semantic Scholar unless named (Chris, D38)


def parse_sources(value: str) -> list[Source] | None:
    """--sources: "all" -> None (all enabled sources), else the named subset (naming a disabled
    source raises SourceDisabledError at build)."""
    return None if value == "all" else [Source(n.strip()) for n in value.split(",")]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--idea-id", required=True, help="benchmark item id, e.g. dev-01")
    parser.add_argument("--budget", type=float, required=True, help="run budget in USD")
    parser.add_argument("--auto-gate1", choices=["approve"], default=None)
    parser.add_argument("--auto-gate2", choices=["approve"], default=None)
    parser.add_argument(
        "--sources",
        default=DEFAULT_SOURCES,
        help="comma-separated subset of local_kb,arxiv,semantic_scholar,openalex, or 'all' "
        f"(all enabled sources; default {DEFAULT_SOURCES}: Semantic Scholar only when named)",
    )
    parser.add_argument(
        "--no-trace",
        action="store_true",
        help="no Langfuse trace even when tracing.enabled (settings.yaml) and keys are set",
    )
    return parser


def _finish_recording(staged: RunReplayStore | None, completed: bool) -> None:
    if staged is None:
        return
    try:
        written = commit_staged(staged, completed=completed)
    except Exception:  # any commit error (busy, disk I/O, mkdir): outputs are already written
        logger.error("committing the recorded LLM entries FAILED", exc_info=True)
        print("Recording could not be saved; the demo cache is unchanged.")
        return
    if completed and written:
        print(f"replay store: {written} recorded LLM entries committed")


def main() -> int:
    args = build_parser().parse_args()

    try:
        settings = get_settings()
        configure_logging(settings.logging.level)
        items = {i.id: i for i in load_benchmark(BENCHMARK)}
        if args.idea_id not in items:
            print(f"Unknown idea id {args.idea_id!r}. Known: {', '.join(sorted(items))}")
            return 2
        idea = agent_input(items[args.idea_id])
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        run_id = f"e2e-{args.idea_id}-{stamp}"
        chosen = parse_sources(args.sources)
        state = initial_state(settings, run_id=run_id, idea=idea, budget_usd=args.budget)
        staged = open_run_store(settings)  # None when off; run-scoped store otherwise
        wiring = build_wiring(
            settings, OUT_DIR / f"{stamp}.checkpoints.sqlite", chosen, replay_store=staged
        )
    except (ConfigError, LLMConfigError, LocalKBConfigError, ValidationError, ValueError) as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        return 2

    print(f"run {run_id}, budget ${args.budget:.2f}\nidea: {idea}\n")
    collector = FailureCollector()
    llm_client.logger.addHandler(collector)
    try:
        tracer = None if args.no_trace else make_run_tracer(settings, tags=["e2e"])
        result = run_graph(wiring, state, run_id, args.auto_gate1, args.auto_gate2, tracer)
    except KeyboardInterrupt:
        _finish_recording(staged, False)
        print("\ninterrupted; checkpoints kept")
        return 130
    except Exception as exc:  # friendly message; details only in the log
        logger.debug("run failed", exc_info=True)
        _finish_recording(staged, False)
        print(f"Run failed ({type(exc).__name__}); see the log for details.", file=sys.stderr)
        return 1
    finally:
        llm_client.logger.removeHandler(collector)

    final: PlannerState = result  # type: ignore[assignment]
    show_assessment(final)
    show_failures(collector.failures)
    report: ResearchReport | None = final.get("report")
    calls = final.get("llm_calls", [])
    print("\n=== Cost ===")
    for c in calls:
        print(f"  {c.node:18} {c.model:45} in={c.tokens_in:6} out={c.tokens_out:5} ${c.usd:.5f}")
    print(f"total: ${sum(c.usd for c in calls):.5f} in {len(calls)} LLM calls")
    if report is not None:
        print(f"status: {report.status.value}; warnings: {report.warnings or '-'}")
    summary = design_summary(final)
    print(f"design: {summary.design_status}; Gate 2 reached: {summary.gate2_reached}")

    out = OUT_DIR / f"{stamp}.json"
    out.write_text(
        json.dumps(state_output(final, collector.failures), default=_json, indent=2),
        encoding="utf-8",
    )
    print(f"\nstate written to {out.relative_to(PROJECT_ROOT)}")
    if report is not None:
        md = OUT_DIR / f"{stamp}.md"
        md.write_text(render_report_markdown(report), encoding="utf-8")
        print(f"report written to {md.relative_to(PROJECT_ROOT)}")
    # Record mode: only a COMPLETED run reaches the shared replay store (after the outputs).
    _finish_recording(staged, report is not None and report.status is RunStatus.COMPLETED)
    return 0


if __name__ == "__main__":
    sys.exit(main())
