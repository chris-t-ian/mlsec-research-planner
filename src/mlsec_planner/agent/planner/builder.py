"""Graph assembly (skeleton).

Planner -> Gate 1 -> literature workers (Send fan-out, max 3) -> merge -> judge context ->
judge -> designer -> critic -> Gate 2 -> writer. The budget_guard node runs before each
phase and routes to the writer when the phase would not fit (graceful); every LLM attempt
inside a node is additionally checked by llm_client (hard stop).
"""

from __future__ import annotations

from typing import Any

from langgraph.graph.state import CompiledStateGraph

from mlsec_planner.agent.planner.deps import GraphDeps
from mlsec_planner.contracts import PlannerState


def build_graph(deps: GraphDeps) -> CompiledStateGraph[PlannerState, Any, Any, Any]:
    """Wire the nodes (each bound to its deps), the routing functions and worker_sends into
    a StateGraph(PlannerState) and compile it with deps.checkpointer.
    """
    raise NotImplementedError
