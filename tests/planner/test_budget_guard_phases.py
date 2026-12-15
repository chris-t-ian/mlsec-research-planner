"""budget_guard: graceful skip of a phase that cannot fit (decision 4), end to end."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import contract_factories as f
import planner_fakes as pf
import pytest
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import Command
from pydantic import SecretStr

from mlsec_planner.agent.planner import nodes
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
from mlsec_planner.agent.planner.llm_client import (
    messages_prompt_tokens,
    structured_prompt_tokens,
    worst_case_cost,
)
from mlsec_planner.agent.planner.messages import judge_prompt, judge_retry_message, worker_prompt
from mlsec_planner.config import Settings
from mlsec_planner.contracts import Gate1Decision, NoveltyOut, RunStatus
from mlsec_planner.events import NullSink

_SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]
# These tests are about the path before design; they must not inherit design_enabled from
# config/settings.yaml (spec 2026-12-15-tests-design-enabled).
SETTINGS = _SETTINGS.model_copy(
    update={"planner": _SETTINGS.planner.model_copy(update={"design_enabled": False})}
)
SINK = NullSink()
STEPS = SETTINGS.planner.worker_max_tool_calls


def guard_deps() -> tuple[BudgetGuardDeps, pf.ScriptedChat, pf.ScriptedChat]:
    worker, worker_chat = pf.tool_llm_deps([], tool_schemas_json='[{"name": "search"}]')
    judge, judge_chat = pf.llm_deps([])
    return (
        BudgetGuardDeps(SETTINGS, SINK, worker, judge, prompts=pf.PROMPTS),
        worker_chat,
        judge_chat,
    )


def guard_state(**over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "run_id": "run-1",
        "idea": "Does Gen-LRA work against TVAE trained on Adult?",
        "budget_usd": 1.0,
        "pivots": 0,
        "plans": [f.research_plan()],  # two sub-questions
        "judge_context": f.judge_context(),
        "llm_calls": [],
        "status": RunStatus.RUNNING,
    }
    return data | over


def literature_estimate(deps: BudgetGuardDeps) -> float:
    """Decision 4, computed independently: n_workers x max_tool_calls x worst-case step."""
    w = deps.worker_llm
    total = 0.0
    for q in f.research_plan().plan.sub_questions:
        system, user = worker_prompt(pf.PROMPTS, q)
        msgs = [SystemMessage(content=system), HumanMessage(content=user)]
        total += STEPS * worst_case_cost(messages_prompt_tokens(w, msgs), w.max_tokens, w.price)
    return total


def test_literature_estimate_is_workers_times_steps_times_worst_step() -> None:
    deps, _, _ = guard_deps()
    got = nodes.phase_estimate_usd(guard_state(), deps, "literature")
    assert got == pytest.approx(literature_estimate(deps))
    one_step = worst_case_cost(0, deps.worker_llm.max_tokens, deps.worker_llm.price)
    assert got >= 2 * STEPS * one_step  # 2 sub-questions, full output cap every step


def test_literature_estimate_caps_workers_at_three() -> None:
    deps, _, _ = guard_deps()
    qs = [f.sub_question(q) for q in ("q1", "q2", "q3")]
    three = guard_state(plans=[f.research_plan(plan=f.plan_out(sub_questions=qs))])
    one = guard_state(plans=[f.research_plan(plan=f.plan_out(sub_questions=qs[:1]))])
    ratio = nodes.phase_estimate_usd(three, deps, "literature") / nodes.phase_estimate_usd(
        one, deps, "literature"
    )
    assert ratio == pytest.approx(3.0)


def test_judge_estimate_is_attempt_plus_retry_on_real_context() -> None:
    deps, _, _ = guard_deps()
    j = deps.judge_llm
    system, user = judge_prompt(pf.PROMPTS, f.research_plan(), f.judge_context())
    one = worst_case_cost(
        structured_prompt_tokens(j, NoveltyOut, system, user), j.max_tokens, j.price
    )
    first_tokens = structured_prompt_tokens(j, NoveltyOut, system, user)
    retry_turn = j.count_tokens(judge_retry_message(pf.PROMPTS, []))
    retry = worst_case_cost(first_tokens + j.max_tokens + retry_turn, j.max_tokens, j.price)
    assert retry > one  # the retry prompt carries the rejected answer and the retry turn
    assert nodes.phase_estimate_usd(guard_state(), deps, "judge") == pytest.approx(one + retry)
    bigger = f.judge_context(
        passages=[f.passage(), f.passage(f.PASSAGE_B, f.PAPER_B, f.TEXT_B * 20)]
    )
    assert nodes.phase_estimate_usd(guard_state(judge_context=bigger), deps, "judge") > one + retry


@pytest.mark.parametrize("phase", ["literature", "judge"])
def test_phase_fits_exactly_and_not_a_cent_less(phase: str) -> None:
    deps, worker_chat, judge_chat = guard_deps()
    estimate = nodes.phase_estimate_usd(guard_state(), deps, phase)  # type: ignore[arg-type]
    spent = [f.llm_call(usd=0.01)]
    fits = guard_state(budget_usd=0.01 + estimate, llm_calls=spent)
    assert nodes.budget_guard(fits, deps, phase=phase) == {}  # type: ignore[arg-type]
    short = guard_state(budget_usd=0.01 + estimate * 0.99, llm_calls=spent)
    assert nodes.budget_guard(short, deps, phase=phase) == {  # type: ignore[arg-type]
        "status": RunStatus.BUDGET_EXHAUSTED
    }
    assert worker_chat.requests == [] and judge_chat.requests == []  # the guard never calls


# --------------------------------------------------------------------------- end to end


def graph_deps(
    planner_steps: list[Any], checkpointer: Any
) -> tuple[GraphDeps, pf.ScriptedChat, pf.ScriptedChat]:
    planner, _ = pf.llm_deps(planner_steps)
    worker, worker_chat = pf.tool_llm_deps([])
    judge, judge_chat = pf.llm_deps([])
    deps = GraphDeps(
        planner=PlannerDeps(SETTINGS, planner, SINK, prompts=pf.PROMPTS),
        gate1=Gate1Deps(SINK),
        literature_worker=LiteratureWorkerDeps(SETTINGS, worker, [], SINK, prompts=pf.PROMPTS),
        merge=MergeDeps(SETTINGS, SINK),
        judge_context=JudgeContextDeps(SETTINGS, SINK),
        judge=JudgeDeps(SETTINGS, judge, SINK, prompts=pf.PROMPTS),
        designer=DesignerDeps(SETTINGS, judge, SINK),
        critic=CriticDeps(SETTINGS, judge, SINK),
        gate2=Gate2Deps(SINK),
        writer=WriterDeps(SETTINGS, SINK),
        budget_guard=BudgetGuardDeps(SETTINGS, SINK, worker, judge, prompts=pf.PROMPTS),
        checkpointer=checkpointer,
    )
    return deps, worker_chat, judge_chat


def test_budget_fits_planning_but_not_literature(tmp_path: Path) -> None:
    """Planner worst case ~0.005 fits 0.02; 2 workers x 6 steps x ~0.004 does not."""
    saver = make_checkpointer(tmp_path / "cp.sqlite")
    deps, worker_chat, judge_chat = graph_deps([pf.structured_reply(f.plan_out())], saver)
    graph = build_graph(deps)
    cfg = {"configurable": {"thread_id": "t"}}
    state = initial_state(SETTINGS, run_id="run-1", idea="Gen-LRA vs TVAE", budget_usd=0.02)
    first = graph.invoke(state, cfg)
    assert "__interrupt__" in first  # planning fitted
    final = graph.invoke(Command(resume=Gate1Decision(action="continue")), cfg)
    assert worker_chat.requests == [] and judge_chat.requests == []
    assert final["status"] == RunStatus.BUDGET_EXHAUSTED
    report = final["report"]
    assert report.status == RunStatus.BUDGET_EXHAUSTED
    assert len(report.plans) == 1 and report.assessment is None
    assert report.n_llm_calls == 1
    assert report.warnings == ["Run budget exhausted: this is a partial report."]
    assert final.get("findings") == []
    saver.conn.close()
