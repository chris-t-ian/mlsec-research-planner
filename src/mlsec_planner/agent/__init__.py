"""LangGraph research agent with a security layer (see mlsec_planner.agent.graph).

Public names are resolved lazily (PEP 562) so that importing a subpackage such as
`mlsec_planner.agent.planner` does not load the legacy Q&A agent.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mlsec_planner.agent.graph import (
        AgentConfigError,
        AgentDeps,
        ResearchAgent,
        confirm_pending_ingest,
        run_turn,
    )
    from mlsec_planner.agent.state import (
        SessionState,
        SourceRef,
        ToolCallOutcome,
        TraceStep,
        TurnResult,
    )

_EXPORTS: dict[str, str] = {
    "AgentConfigError": "mlsec_planner.agent.graph",
    "AgentDeps": "mlsec_planner.agent.graph",
    "ResearchAgent": "mlsec_planner.agent.graph",
    "confirm_pending_ingest": "mlsec_planner.agent.graph",
    "run_turn": "mlsec_planner.agent.graph",
    "SessionState": "mlsec_planner.agent.state",
    "SourceRef": "mlsec_planner.agent.state",
    "ToolCallOutcome": "mlsec_planner.agent.state",
    "TraceStep": "mlsec_planner.agent.state",
    "TurnResult": "mlsec_planner.agent.state",
}

__all__ = [
    "AgentConfigError",
    "AgentDeps",
    "ResearchAgent",
    "SessionState",
    "SourceRef",
    "ToolCallOutcome",
    "TraceStep",
    "TurnResult",
    "confirm_pending_ingest",
    "run_turn",
]


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_EXPORTS))
