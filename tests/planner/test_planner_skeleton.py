"""Stream A skeletons: every node, router and the builder are called with valid contract
objects and must raise NotImplementedError until implemented (strict xfail).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import contract_factories as f
import pytest
from pydantic import BaseModel, SecretStr

from mlsec_planner.agent.planner import builder, critic_checks, nodes, routing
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
from mlsec_planner.agent.planner.llm_client import LLMClientDeps, ToolLLMClientDeps
from mlsec_planner.config import Settings
from mlsec_planner.contracts import CheckName, quote_matches
from mlsec_planner.events import NullSink

NOT_IMPLEMENTED = pytest.mark.xfail(strict=True, raises=NotImplementedError)


class NoLLM:
    """Fails loudly if a skeleton test ever reaches a model."""

    def invoke_structured(self, schema: type[BaseModel], system: str, user: str) -> Any:
        raise AssertionError("skeleton tests must not call an LLM")

    def invoke_messages(self, messages: Any) -> Any:
        raise AssertionError("skeleton tests must not call an LLM")


SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]
SINK = NullSink()
LLM = LLMClientDeps.from_settings(SETTINGS, NoLLM(), SETTINGS.models.main)  # type: ignore[arg-type]
TOOL_LLM = ToolLLMClientDeps.from_settings(SETTINGS, NoLLM(), SETTINGS.models.main)  # type: ignore[arg-type]
STATE: Any = f.planner_state()

GRAPH_DEPS = GraphDeps(
    planner=PlannerDeps(SETTINGS, LLM, SINK),
    gate1=Gate1Deps(SINK),
    literature_worker=LiteratureWorkerDeps(SETTINGS, TOOL_LLM, {}, SINK),
    merge=MergeDeps(SETTINGS, SINK),
    judge_context=JudgeContextDeps(SETTINGS, SINK),
    judge=JudgeDeps(SETTINGS, LLM, SINK),
    designer=DesignerDeps(SETTINGS, LLM, SINK),
    critic=CriticDeps(SETTINGS, LLM, SINK),
    gate2=Gate2Deps(SINK),
    writer=WriterDeps(SETTINGS, SINK),
    budget_guard=BudgetGuardDeps(SETTINGS, SINK),
    checkpointer=None,
)
D = GRAPH_DEPS

CALLS: dict[str, Callable[[], object]] = {
    # nodes
    "planner_node": lambda: nodes.planner_node(STATE, D.planner),
    "gate1_node": lambda: nodes.gate1_node(STATE, D.gate1),
    "literature_worker_node": lambda: nodes.literature_worker_node(
        f.worker_task(), D.literature_worker
    ),
    "merge_node": lambda: nodes.merge_node(STATE, D.merge),
    "build_judge_context": lambda: nodes.build_judge_context(STATE, D.judge_context),
    "judge_node": lambda: nodes.judge_node(STATE, D.judge),
    "designer_node": lambda: nodes.designer_node(STATE, D.designer),
    "critic_node": lambda: nodes.critic_node(STATE, D.critic),
    "gate2_node": lambda: nodes.gate2_node(STATE, D.gate2),
    "writer_node": lambda: nodes.writer_node(STATE, D.writer),
    "budget_guard": lambda: nodes.budget_guard(STATE, D.budget_guard),
    # routing
    "after_gate1": lambda: routing.after_gate1(STATE),
    "after_merge": lambda: routing.after_merge(STATE),
    "after_judge": lambda: routing.after_judge(STATE),
    "after_critic": lambda: routing.after_critic(STATE),
    "after_gate2": lambda: routing.after_gate2(STATE),
    "worker_sends": lambda: routing.worker_sends(STATE),
    # graph
    "build_graph": lambda: builder.build_graph(GRAPH_DEPS),
    # critic checks
    "check_quote_match": lambda: critic_checks.check_quote_match(f.assessment(), f.judge_context()),
    "check_baseline": lambda: critic_checks.check_baseline(f.design()),
    "check_seeds": lambda: critic_checks.check_seeds(f.design()),
    "check_sample_size": lambda: critic_checks.check_sample_size(f.design()),
    "check_budget": lambda: critic_checks.check_budget(f.design(), 0.5),
    "check_template_runnable": lambda: critic_checks.check_template_runnable(f.design()),
}


@NOT_IMPLEMENTED
@pytest.mark.parametrize("name", sorted(CALLS))
def test_skeleton_not_implemented(name: str) -> None:
    CALLS[name]()


def test_every_deterministic_check_has_a_function() -> None:
    expected = set(CheckName) - {CheckName.OVERCLAIMING}
    assert set(critic_checks.DETERMINISTIC_CHECKS) == expected


def test_quote_check_uses_contract_matcher() -> None:
    assert critic_checks.QUOTE_MATCHER is quote_matches
