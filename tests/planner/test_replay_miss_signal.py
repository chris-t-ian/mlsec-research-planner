"""A node that fails on a demo-replay miss says so in its step_finished metadata."""

from __future__ import annotations

from typing import Any

import contract_factories as f
import planner_fakes as pf
import test_designer_node as designer_tests
import test_literature as lit
import test_planner_node as planner_tests
from langchain_core.messages import AIMessage

from mlsec_planner.agent.planner import nodes
from mlsec_planner.agent.planner.deps import DesignerDeps, LiteratureWorkerDeps, PlannerDeps
from mlsec_planner.contracts import RunStatus
from mlsec_planner.events import (
    FAILURE_KEY,
    FAILURE_LLM_ERROR,
    FAILURE_REPLAY_MISS,
    RecordingSink,
)
from mlsec_planner.llm import ReplayMissError


def finished(sink: RecordingSink, step_id: str) -> list[dict[str, Any]]:
    return [
        e.data for e in sink.events if e.kind == "step_finished" and e.data["step_id"] == step_id
    ]


def run_planner(steps: list[Any], **state: Any) -> tuple[dict[str, Any], RecordingSink]:
    llm, _ = pf.llm_deps(steps)
    sink = RecordingSink()
    deps = PlannerDeps(planner_tests.SETTINGS, llm, sink, prompts=pf.PROMPTS)
    return nodes.planner_node(planner_tests.first_pass_state(**state), deps), sink  # type: ignore[arg-type]


def test_constants() -> None:
    assert (FAILURE_KEY, FAILURE_REPLAY_MISS, FAILURE_LLM_ERROR) == (
        "failure",
        "replay_miss",
        "llm_error",
    )


def test_structured_node_replay_miss() -> None:
    update, sink = run_planner([ReplayMissError()])
    assert update["status"] == RunStatus.FAILED
    (event,) = finished(sink, "planner")
    assert event["metadata"][FAILURE_KEY] == FAILURE_REPLAY_MISS
    assert event["metadata"]["status"] == str(RunStatus.FAILED)


def test_designer_second_call_replay_miss() -> None:
    llm, _ = pf.llm_deps([designer_tests.prose_reply(), ReplayMissError()])
    sink = RecordingSink()
    deps = DesignerDeps(designer_tests.SETTINGS, llm, sink, prompts=pf.PROMPTS)
    update = nodes.designer_node(designer_tests.design_state(), deps)  # type: ignore[arg-type]
    assert update["status"] == RunStatus.FAILED
    (event,) = finished(sink, "designer")
    assert event["metadata"][FAILURE_KEY] == FAILURE_REPLAY_MISS


def test_llm_error_is_marked_llm_error() -> None:
    update, sink = run_planner([pf.unparseable_reply()] * 3)
    assert update["status"] == RunStatus.FAILED
    (event,) = finished(sink, "planner")
    assert event["metadata"][FAILURE_KEY] == FAILURE_LLM_ERROR
    assert event["metadata"][FAILURE_KEY] != FAILURE_REPLAY_MISS


def test_budget_exhaustion_has_no_failure_key() -> None:
    update, sink = run_planner([pf.structured_reply(f.plan_out())], budget_usd=1e-6)
    assert update["status"] == RunStatus.BUDGET_EXHAUSTED
    (event,) = finished(sink, "planner")
    assert FAILURE_KEY not in event["metadata"]


def run_worker(steps: list[Any]) -> tuple[dict[str, Any], RecordingSink]:
    llm, _ = pf.tool_llm_deps(steps)
    sink = RecordingSink()
    deps = LiteratureWorkerDeps(lit.SETTINGS, llm, [lit.ok_source()], sink, prompts=pf.PROMPTS)
    return nodes.literature_worker_node(f.worker_task(), deps), sink


def test_worker_replay_miss() -> None:
    out, sink = run_worker([ReplayMissError()])
    assert out["findings"][0].papers == []
    (event,) = [e for e in sink.events if e.kind == "step_finished"]
    assert event.data["metadata"][FAILURE_KEY] == FAILURE_REPLAY_MISS


def test_worker_normal_finish_has_no_failure_key() -> None:
    steps: list[Any] = [AIMessage(content="done", usage_metadata=pf.usage(10, 10))]
    _, sink = run_worker(steps)
    (event,) = [e for e in sink.events if e.kind == "step_finished"]
    assert FAILURE_KEY not in event.data["metadata"]
