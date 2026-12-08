"""Budget guard skeleton: strict xfail until implemented."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import contract_factories as f
import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from pydantic import BaseModel, ValidationError

from mlsec_planner.agent.planner.llm_client import (
    BudgetExceeded,
    GuardedLLMCallError,
    LLMClientDeps,
    ModelPrice,
    ToolLLMClientDeps,
    guarded_call,
    guarded_messages_call,
    worst_case_cost,
)
from mlsec_planner.contracts import PlanOut
from mlsec_planner.llm import AttemptHooks, AttemptRefused, LLMCallError

NOT_IMPLEMENTED = pytest.mark.xfail(strict=True, raises=NotImplementedError)
PRICE = ModelPrice(usd_per_input_token=1e-6, usd_per_output_token=4e-6)


class NoLLM:
    def invoke_structured(
        self, schema: type[BaseModel], system: str, user: str, *, hooks: AttemptHooks | None = None
    ) -> Any:
        raise AssertionError("skeleton tests must not call an LLM")

    def invoke_messages(
        self, messages: Sequence[BaseMessage], *, hooks: AttemptHooks | None = None
    ) -> AIMessage:
        raise AssertionError("skeleton tests must not call an LLM")


DEPS = LLMClientDeps(llm=NoLLM(), model="test/model-20260101", price=PRICE, max_tokens=1000)
TOOL_DEPS = ToolLLMClientDeps(
    llm=NoLLM(), model="test/model-20260101", price=PRICE, max_tokens=1000
)
MESSAGES = [HumanMessage(content="find prior work")]


def test_budget_exceeded_carries_spent_and_limit() -> None:
    exc = BudgetExceeded(spent_usd=0.14, limit_usd=0.15)
    assert isinstance(exc, Exception)
    assert (exc.spent_usd, exc.limit_usd) == (0.14, 0.15)
    assert "0.1400" in str(exc) and "0.1500" in str(exc)
    assert exc.llm_calls == []


def test_budget_exceeded_is_an_attempt_refusal() -> None:
    """The wrapper re-raises AttemptRefused unchanged, so BudgetExceeded must be one."""
    calls = [f.llm_call(usd=0.01)]
    exc = BudgetExceeded(spent_usd=0.01, limit_usd=0.02, llm_calls=calls)
    assert isinstance(exc, AttemptRefused)
    assert exc.llm_calls == calls


def test_guarded_llm_call_error_is_an_llm_call_error() -> None:
    calls = [f.llm_call(usd=0.01), f.llm_call(usd=0.02)]
    exc = GuardedLLMCallError("failed", calls)
    assert isinstance(exc, LLMCallError)
    assert exc.llm_calls == calls


def test_model_price_rejects_negative() -> None:
    with pytest.raises(ValidationError):
        ModelPrice(usd_per_input_token=-1.0, usd_per_output_token=0.0)


@NOT_IMPLEMENTED
def test_worst_case_cost() -> None:
    worst_case_cost(prompt_tokens=2000, max_tokens=1000, price=PRICE)


@NOT_IMPLEMENTED
def test_guarded_call_within_budget() -> None:
    guarded_call(f.planner_state(budget_usd=1.0), DEPS, "planner", PlanOut, "sys", "user")


@NOT_IMPLEMENTED
def test_guarded_call_over_budget() -> None:
    """Refused before the first attempt: no request at all."""
    state = f.planner_state(budget_usd=0.001, llm_calls=[f.llm_call(usd=0.001)])
    guarded_call(state, DEPS, "planner", PlanOut, "sys", "user")


@NOT_IMPLEMENTED
def test_guarded_call_checks_budget_before_each_retry() -> None:
    """A retry whose worst case no longer fits is refused; the first attempt's LLMCall is
    carried by BudgetExceeded."""
    guarded_call(f.planner_state(budget_usd=0.01), DEPS, "planner", PlanOut, "sys", "user")


@NOT_IMPLEMENTED
def test_guarded_call_returns_one_llm_call_per_attempt() -> None:
    guarded_call(f.planner_state(budget_usd=1.0), DEPS, "planner", PlanOut, "sys", "user")


@NOT_IMPLEMENTED
def test_guarded_messages_call_within_worker_share() -> None:
    task = f.worker_task(budget_usd_remaining=0.05)
    guarded_messages_call(task, 0.0, TOOL_DEPS, "literature_worker", MESSAGES)


@NOT_IMPLEMENTED
def test_guarded_messages_call_over_worker_share() -> None:
    """The worker's own spend counts against its share, not the whole run budget."""
    task = f.worker_task(budget_usd_remaining=0.001)
    guarded_messages_call(task, 0.001, TOOL_DEPS, "literature_worker", MESSAGES)
