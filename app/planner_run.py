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
    PlannerState,
)

logger = logging.getLogger("app.planner")

RUNS_DIR = PROJECT_ROOT / "runs" / "app"  # gitignored

AskGate1 = Callable[[Gate1Request], Awaitable[Gate1Decision]]
AskGate2 = Callable[[Gate2Request], Awaitable[Gate2Decision]]
Offload = Callable[..., Awaitable[Any]]


class LogSink:
    """EventSink that only logs (per-step progress UI is a later spec)."""

    def step_started(self, step_id: str, name: str, input: Any) -> None:
        logger.info("step started: %s", step_id)

    def step_finished(
        self, step_id: str, output: Any, metadata: dict[str, Any] | None = None
    ) -> None:
        logger.info("step finished: %s", step_id)

    def tool_result(self, name: str, args: dict[str, Any], result: Any) -> None:
        logger.debug("tool result: %s", name)

    def token(self, text: str) -> None:
        pass

    def answer_ready(self, answer: Any, verifying: bool) -> None:
        pass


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
) -> PlannerState:
    """Run the graph to its end, answering every gate. Returns the final state."""
    result = await offload(graph.invoke, state, config)
    while "__interrupt__" in result:
        request = result["__interrupt__"][0].value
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
) -> PlannerState:
    """Build the wiring, run the graph and always close the wiring."""
    run_id = run_id or new_run_id()
    state = initial_state(settings, run_id=run_id, idea=idea)
    wiring = await offload(wiring_factory, settings, checkpoint_path(run_id))
    try:
        graph = build_graph(wiring.deps)
        config = {"configurable": {"thread_id": run_id}}
        return await drive_graph(
            graph, state, config, ask_gate1=ask_gate1, ask_gate2=ask_gate2, offload=offload
        )
    finally:
        wiring.close()
