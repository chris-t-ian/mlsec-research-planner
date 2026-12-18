"""Interrupt/resume loop of the planner graph (no chainlit import; the UI is injected).

``drive_graph`` is the loop of scripts/run_planner_e2e.py::run_graph: invoke, then while the
result holds ``__interrupt__`` ask the matching gate and resume with ``Command(resume=...)``
(never None). An invalid resume makes the graph re-interrupt with ``request.error``; the
gate UI shows it and asks again. The graph and its SqliteSaver are synchronous, so every
``invoke`` goes through the injected ``offload`` (``cl.make_async`` in the app).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from langgraph.types import Command

from mlsec_planner.agent.planner.builder import build_graph, initial_state
from mlsec_planner.agent.planner.wiring import Wiring
from mlsec_planner.config import PROJECT_ROOT, Settings
from mlsec_planner.contracts import (
    Gate1Decision,
    Gate1Request,
    Gate2Decision,
    Gate2Request,
    PaperRef,
    PlannerState,
)
from mlsec_planner.tracing import RunTracer

logger = logging.getLogger("app.planner")

RUNS_DIR = PROJECT_ROOT / "runs" / "app"  # gitignored

AskGate1 = Callable[[Gate1Request], Awaitable[Gate1Decision]]
AskGate2 = Callable[[Gate2Request], Awaitable[Gate2Decision]]
Offload = Callable[..., Awaitable[Any]]
OnPapers = Callable[[list[PaperRef]], None]


def papers_in_state(values: Any) -> list[PaperRef]:
    """The typed PaperRefs of the graph state (judge context first, then the merged literature),
    read only. Display data: authors and year for the citation labels."""
    papers: list[PaperRef] = []
    for key in ("judge_context", "literature"):
        part = values.get(key) if hasattr(values, "get") else None
        papers += list(getattr(part, "papers", None) or [])
    return papers


def _state_papers(graph: Any, config: dict[str, Any], result: Any) -> list[PaperRef]:
    """The papers at an interrupt: the invoke result carries the state values; a graph state
    snapshot is the fallback."""
    papers = papers_in_state(result)
    if papers or not hasattr(graph, "get_state"):
        return papers
    try:
        return papers_in_state(graph.get_state(config).values)
    except Exception:
        logger.debug("No graph state snapshot for the citation labels", exc_info=True)
        return []


def new_run_id() -> str:
    return f"app-{uuid.uuid4().hex[:10]}"


def checkpoint_path(run_id: str, runs_dir: Path | None = None) -> Path:
    runs_dir = RUNS_DIR if runs_dir is None else runs_dir  # resolved at call time
    runs_dir.mkdir(parents=True, exist_ok=True)
    return runs_dir / f"{run_id}.checkpoints.sqlite"


async def drive_graph(
    graph: Any,
    state: PlannerState,
    config: dict[str, Any],
    *,
    ask_gate1: AskGate1,
    ask_gate2: AskGate2,
    offload: Offload = asyncio.to_thread,
    on_papers: OnPapers | None = None,
) -> PlannerState:
    """Run the graph to its end, answering every gate. Returns the final state. ``on_papers``
    gets the typed PaperRefs of the state before each gate is asked (display only)."""
    result = await offload(graph.invoke, state, config)
    while "__interrupt__" in result:
        request = result["__interrupt__"][0].value
        if on_papers is not None:
            try:
                on_papers(_state_papers(graph, config, result))
            except Exception:  # labels are display only: the gate is asked with plain ids
                logger.exception("Reading the papers for the citation labels failed")
        if getattr(request, "kind", None) == "gate1":
            decision: Gate1Decision | Gate2Decision = await ask_gate1(request)
        else:
            decision = await ask_gate2(request)
        result = await offload(graph.invoke, Command(resume=decision), config)
    return result  # type: ignore[no-any-return]


async def run_planner(
    settings: Settings,
    idea: str,
    *,
    wiring_factory: Callable[[Settings, Path], Wiring],
    ask_gate1: AskGate1,
    ask_gate2: AskGate2,
    offload: Offload = asyncio.to_thread,
    run_id: str | None = None,
    on_papers: OnPapers | None = None,
    tracer: RunTracer | None = None,
) -> PlannerState:
    """Build the wiring, run the graph and always close the wiring. With a `tracer` the run
    is traced to Langfuse (session id = run id) and flushed at the end."""
    run_id = run_id or new_run_id()
    state = initial_state(settings, run_id=run_id, idea=idea)
    wiring = await offload(wiring_factory, settings, checkpoint_path(run_id))
    try:
        graph = build_graph(wiring.deps)
        config: dict[str, Any] = {"configurable": {"thread_id": run_id}}
        if tracer is not None:
            config = tracer.run_config(config, run_id)
        return await drive_graph(
            graph,
            state,
            config,
            ask_gate1=ask_gate1,
            ask_gate2=ask_gate2,
            offload=offload,
            on_papers=on_papers,
        )
    finally:
        wiring.close()
        if tracer is not None:
            await offload(tracer.flush)
