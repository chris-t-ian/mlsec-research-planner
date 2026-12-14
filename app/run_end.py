"""Markdown of the end of a planner run (pure: no chainlit, no plotly).

The writer report comes from core (``render_report_markdown`` escapes free text). Without a
report the run ends with a friendly line from the final status; never a stack trace.
"""

from __future__ import annotations

from mlsec_planner.agent.planner.report_markdown import render_report_markdown
from mlsec_planner.contracts import PlannerState, RunStatus

STATUS_LINES = {
    RunStatus.STOPPED_BY_USER: "The run was stopped at your request. Nothing more was done.",
    RunStatus.BUDGET_EXHAUSTED: "The run stopped because its budget was used up.",
    RunStatus.FAILED: "The run failed. Details are in the server log.",
    RunStatus.COMPLETED: "The run finished.",
    RunStatus.RUNNING: "The run ended without a final status.",
}
TIMEOUT_STOP_LINE = "The run was stopped because no answer arrived in time. Nothing more was done."
RUN_FAILED = "The planner run failed before it finished. Details are in the server log."


def cost_line(state: PlannerState) -> str | None:
    calls = state.get("llm_calls", [])
    if not calls:
        return None
    total = sum(c.usd for c in calls)
    return f"Cost: ${total:.4f} in {len(calls)} LLM calls."


def run_end_markdown(state: PlannerState, timed_out: bool = False) -> str:
    report = state.get("report")
    parts: list[str] = []
    if report is not None:
        parts.append(render_report_markdown(report))
    else:
        status = state.get("status", RunStatus.RUNNING)
        if timed_out and status == RunStatus.STOPPED_BY_USER:
            parts.append(TIMEOUT_STOP_LINE)
        else:
            parts.append(STATUS_LINES.get(status, STATUS_LINES[RunStatus.RUNNING]))
    cost = cost_line(state)
    if cost:
        parts.append(cost)
    return "\n\n".join(parts)
