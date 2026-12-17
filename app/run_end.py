"""Markdown of the end of a planner run (pure: no chainlit, no plotly).

The writer report comes from core (``render_report_markdown`` escapes free text). Without a
report the run ends with a friendly line from the final status; never a stack trace.
"""

from __future__ import annotations

from demo_mode import REPLAY_MISS_LINE, WORKER_MISS_LINE, step_miss_line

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
SETUP_ERROR = (
    "The planner is not configured correctly, so it cannot start. "
    "Please check config/settings.yaml and the API keys in .env."
)
RUN_FAILED = "The planner run failed before it finished. Details are in the server log."


def cost_values(state: PlannerState | None) -> tuple[float, int] | None:
    """Typed cost of a final state: (total usd, number of LLM calls); None without calls."""
    calls = (state or {}).get("llm_calls", [])
    if not calls:
        return None
    return sum(c.usd for c in calls), len(calls)


def cost_line(state: PlannerState) -> str | None:
    values = cost_values(state)
    if values is None:
        return None
    return f"Cost: ${values[0]:.4f} in {values[1]} LLM calls."


def run_end_markdown(
    state: PlannerState,
    timed_out: bool = False,
    replay_miss: bool = False,
    miss_step: str | None = None,
) -> str:
    """``replay_miss``: the run's ProgressSink saw a step_finished marked replay_miss.
    ``miss_step``: kind of the first missed step that is not a literature worker (or None)."""
    report = state.get("report")
    parts: list[str] = []
    if report is not None:
        parts.append(render_report_markdown(report))
    else:
        status = state.get("status", RunStatus.RUNNING)
        if status == RunStatus.FAILED and replay_miss:
            parts.append(step_miss_line(miss_step) if miss_step else REPLAY_MISS_LINE)
        elif timed_out and status == RunStatus.STOPPED_BY_USER:
            parts.append(TIMEOUT_STOP_LINE)
        else:
            parts.append(STATUS_LINES.get(status, STATUS_LINES[RunStatus.RUNNING]))
    finished = report is not None or state.get("status") == RunStatus.COMPLETED
    if replay_miss and finished:  # a literature worker miss does not fail the run
        parts.append(WORKER_MISS_LINE)
    cost = cost_line(state)
    if cost:
        parts.append(cost)
    return "\n\n".join(parts)
