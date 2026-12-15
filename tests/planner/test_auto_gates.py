"""Gate 2 auto-answer (auto_gates, run_summary) and its use by run_planner_e2e.run_graph.
Fake graphs only: no LLM, no network."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import contract_factories as f
import pytest
from test_e2e_script import FakeWiring, script

from mlsec_planner.agent.planner.auto_gates import approve_decision, drive_graph
from mlsec_planner.agent.planner.run_summary import design_summary
from mlsec_planner.contracts import (
    CheckName,
    Gate1Decision,
    Gate2Decision,
    Gate2Request,
    RunStatus,
)


class ScriptedGraph:
    """Returns the scripted results one by one; records every invoke input."""

    def __init__(self, *results: dict[str, Any]) -> None:
        self.results = list(results)
        self.inputs: list[Any] = []

    def invoke(self, state: Any, config: Any) -> dict[str, Any]:
        self.inputs.append(state)
        return self.results.pop(0)


def interrupt(request: Any) -> dict[str, Any]:
    return {"__interrupt__": [SimpleNamespace(value=request)]}


def resume_value(command: Any) -> Any:
    return command.resume


def test_approve_decision_per_gate() -> None:
    assert approve_decision(f.gate1_request()) == Gate1Decision(action="continue")
    assert approve_decision(f.gate2_request()) == Gate2Decision(action="approve")


def test_run_reaching_gate_2_is_resumed_with_approve_and_ends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = ScriptedGraph(
        interrupt(f.gate1_request()), interrupt(f.gate2_request()), {"status": "completed"}
    )
    monkeypatch.setattr(script, "build_graph", lambda deps: graph)
    w = FakeWiring()
    out = script.run_graph(w, f.planner_state(), "r", "approve", "approve")
    assert out == {"status": "completed"}
    assert [resume_value(i) for i in graph.inputs[1:]] == [
        Gate1Decision(action="continue"),
        Gate2Decision(action="approve"),
    ]
    assert w.closed == 1


def test_run_that_ends_before_gate_2_still_works(monkeypatch: pytest.MonkeyPatch) -> None:
    graph = ScriptedGraph(interrupt(f.gate1_request()), {"status": "completed"})  # already_done
    monkeypatch.setattr(script, "build_graph", lambda deps: graph)
    assert script.run_graph(FakeWiring(), f.planner_state(), "r", "approve") == {
        "status": "completed"
    }
    assert len(graph.inputs) == 2


def test_drive_graph_uses_the_answer_callback() -> None:
    graph = ScriptedGraph(interrupt(f.gate2_request()), {"done": True})
    seen: list[Any] = []

    def answer(request: Any) -> Any:
        seen.append(request)
        return {"action": "stop"}

    assert drive_graph(graph, {}, {}, answer) == {"done": True}
    assert isinstance(seen[0], Gate2Request) and resume_value(graph.inputs[1]) == {"action": "stop"}


def test_gate2_without_auto_asks_on_the_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = iter(["x", "r", "make it smaller", "a"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert script.ask_gate2(f.gate2_request(), None) == {
        "action": "revise",
        "feedback": "make it smaller",
    }
    assert script.ask_gate2(f.gate2_request(), None) == {"action": "approve"}


def test_auto_gate2_flag_is_parsed() -> None:
    parser = script.build_parser()
    args = parser.parse_args(["--idea-id", "dev-01", "--budget", "0.1", "--auto-gate2", "approve"])
    assert args.auto_gate2 == "approve"
    assert parser.parse_args(["--idea-id", "d", "--budget", "1"]).auto_gate2 is None


def test_state_output_holds_the_design_summary() -> None:
    state = f.planner_state(
        critic=f.critic_report(findings=[f.critic_finding(check=CheckName.SEEDS)]), revisions=1
    )
    out = script.state_output(state, [])  # type: ignore[arg-type]
    d = out["design_summary"]
    assert d["design_status"] == "designed" and d["template"] == "mia_gen_lra"
    assert d["config_valid"] is True and d["gate2_reached"] is True and d["revisions"] == 1
    assert d["critic_checks"]["seeds"] == "warning" and d["critic_checks"]["baseline"] == "ok"
    assert (d["overclaim_status"], d["overclaim_findings"]) == ("disabled", 0)


def test_design_summary_of_a_run_that_ended_before_design() -> None:
    state = {"status": RunStatus.COMPLETED, "assessment": f.assessment()}
    d = design_summary(state)  # type: ignore[arg-type]
    assert (d.design_status, d.template, d.config_valid) == ("not_designed", None, None)
    assert d.critic_checks == {} and not d.gate2_reached


def test_design_summary_counts_o3_findings_and_blockers() -> None:
    critic = f.critic_report(
        overclaim_status="ok",
        findings=[
            f.critic_finding(check=CheckName.OVERCLAIMING, origin="llm"),
            f.critic_finding(check=CheckName.BUDGET, severity="blocker"),
        ],
    )
    d = design_summary(f.planner_state(critic=critic))  # type: ignore[arg-type]
    assert d.overclaim_status == "ok" and d.overclaim_findings == 1
    assert d.critic_checks["budget"] == "blocker" and d.critic_checks["overclaiming"] == "warning"
