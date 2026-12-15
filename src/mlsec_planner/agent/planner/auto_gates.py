"""Answer the graph's human gates in a loop; shared by the e2e script, the bake-off and the
eval runner. The answer callback decides (terminal, or `approve_decision`); this module only
drives the interrupts. No I/O here."""

from collections.abc import Callable
from typing import Any

from langgraph.types import Command

from mlsec_planner.contracts import Gate1Decision, Gate1Request, Gate2Decision, Gate2Request

Answer = Callable[[Gate1Request | Gate2Request], Any]


def approve_decision(request: Gate1Request | Gate2Request) -> Gate1Decision | Gate2Decision:
    """Gate 1: continue; Gate 2: approve (ends at the writer). Revise is never automated."""
    if isinstance(request, Gate2Request):
        return Gate2Decision(action="approve")
    return Gate1Decision(action="continue")


def drive_graph(graph: Any, state: Any, config: dict[str, Any], answer: Answer) -> Any:
    """Invoke `graph`; resume every interrupt with `answer(request)` until the run ends."""
    result = graph.invoke(state, config)
    while "__interrupt__" in result:
        request = result["__interrupt__"][0].value
        result = graph.invoke(Command(resume=answer(request)), config)
    return result
