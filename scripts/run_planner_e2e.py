"""End-to-end smoke run of the research planner with REAL OpenRouter calls (costs money).

    uv run python scripts/run_planner_e2e.py --idea-id dev-01 --budget 0.10 [--auto-gate1 approve]

Planner -> Gate 1 -> literature workers (local KB only) -> merge -> judge -> writer, with
the models from config/settings.yaml. The idea comes from benchmarks/novelty/dev.yaml via
agent_input() (idea only, never notes or labels). Gate 1 is answered on the terminal, or
automatically with --auto-gate1 approve (= continue at every Gate 1).

Prints the plan, retrieved vs judged paper ids, verdict with quotes and the quote check,
failed sources and the total cost from the LLMCalls; writes the full state as JSON to
runs/e2e/<timestamp>.json (checkpoints next to it). Not part of the test suite.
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

from langgraph.types import Command
from pydantic import BaseModel, ValidationError

from mlsec_planner.agent.planner.builder import build_graph, initial_state
from mlsec_planner.agent.planner.checkpoint import make_checkpointer
from mlsec_planner.agent.planner.deps import (
    BudgetGuardDeps,
    CriticDeps,
    DesignerDeps,
    Gate1Deps,
    Gate2Deps,
    GraphDeps,
    JudgeContextDeps,
    JudgeDeps,
    LiteratureWorkerDeps,
    MergeDeps,
    PlannerDeps,
    WriterDeps,
)
from mlsec_planner.agent.planner.llm_client import structured_client, tool_client
from mlsec_planner.agent.planner.worker_tools import worker_tools
from mlsec_planner.benchmark.novelty import agent_input, load_benchmark
from mlsec_planner.config import PROJECT_ROOT, ConfigError, configure_logging, get_settings
from mlsec_planner.contracts import (
    Gate1Decision,
    Gate1Request,
    NoveltyAssessment,
    PlannerState,
    ResearchReport,
)
from mlsec_planner.llm import LLMConfigError
from mlsec_planner.retrieval.strategies import RetrievalDeps
from mlsec_planner.tools.sources.local_kb import LocalKBClient, LocalKBConfigError, LocalKBDeps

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


def _json(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, set | frozenset):
        return sorted(value)
    return str(value)


def build_deps(settings: Any, checkpoint_path: Path) -> GraphDeps:
    sink = PrintSink()
    sources = [LocalKBClient(LocalKBDeps(settings, RetrievalDeps.from_settings(settings)))]
    planner_llm = structured_client(settings, "main")
    judge_llm = structured_client(settings, "judge")
    worker_llm = tool_client(settings, "main", worker_tools(sources))
    return GraphDeps(
        planner=PlannerDeps(settings, planner_llm, sink),
        gate1=Gate1Deps(sink),
        literature_worker=LiteratureWorkerDeps(settings, worker_llm, sources, sink),
        merge=MergeDeps(settings, sink),
        judge_context=JudgeContextDeps(settings, sink),
        judge=JudgeDeps(settings, judge_llm, sink),
        designer=DesignerDeps(settings, planner_llm, sink),  # not wired this session
        critic=CriticDeps(settings, judge_llm, sink),  # not wired this session
        gate2=Gate2Deps(sink),
        writer=WriterDeps(settings, sink),
        budget_guard=BudgetGuardDeps(settings, sink, worker_llm, judge_llm),
        checkpointer=make_checkpointer(checkpoint_path),
    )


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--idea-id", required=True, help="benchmark item id, e.g. dev-01")
    parser.add_argument("--budget", type=float, required=True, help="run budget in USD")
    parser.add_argument("--auto-gate1", choices=["approve"], default=None)
    args = parser.parse_args()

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
        deps = build_deps(settings, OUT_DIR / f"{stamp}.checkpoints.sqlite")
        state = initial_state(settings, run_id=run_id, idea=idea, budget_usd=args.budget)
    except (ConfigError, LLMConfigError, LocalKBConfigError, ValidationError, ValueError) as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        return 2

    print(f"run {run_id}, budget ${args.budget:.2f}\nidea: {idea}\n")
    graph = build_graph(deps)
    config = {"configurable": {"thread_id": run_id}}
    try:
        result = graph.invoke(state, config)
        while "__interrupt__" in result:
            request = result["__interrupt__"][0].value
            result = graph.invoke(Command(resume=ask_gate1(request, args.auto_gate1)), config)
    except KeyboardInterrupt:
        print("\ninterrupted; checkpoints kept")
        return 130
    except Exception as exc:  # friendly message; details only in the log
        logger.debug("run failed", exc_info=True)
        print(f"Run failed ({type(exc).__name__}); see the log for details.", file=sys.stderr)
        return 1
    finally:
        if deps.checkpointer is not None:
            deps.checkpointer.conn.close()  # type: ignore[attr-defined]

    final: PlannerState = result  # type: ignore[assignment]
    show_assessment(final)
    report: ResearchReport | None = final.get("report")
    calls = final.get("llm_calls", [])
    print("\n=== Cost ===")
    for c in calls:
        print(f"  {c.node:18} {c.model:45} in={c.tokens_in:6} out={c.tokens_out:5} ${c.usd:.5f}")
    print(f"total: ${sum(c.usd for c in calls):.5f} in {len(calls)} LLM calls")
    if report is not None:
        print(f"status: {report.status.value}; warnings: {report.warnings or '-'}")

    out = OUT_DIR / f"{stamp}.json"
    out.write_text(json.dumps(dict(final), default=_json, indent=2), encoding="utf-8")
    print(f"\nstate written to {out.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
