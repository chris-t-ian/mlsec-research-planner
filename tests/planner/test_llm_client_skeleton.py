"""Budget guard skeleton: strict xfail until implemented."""

from __future__ import annotations

from typing import Any

import contract_factories as f
import pytest
from pydantic import BaseModel, ValidationError

from mlsec_planner.agent.planner.llm_client import (
    BudgetExceeded,
    LLMClientDeps,
    ModelPrice,
    guarded_call,
    worst_case_cost,
)
from mlsec_planner.contracts import PlanOut

NOT_IMPLEMENTED = pytest.mark.xfail(strict=True, raises=NotImplementedError)
PRICE = ModelPrice(usd_per_input_token=1e-6, usd_per_output_token=4e-6)


class NoLLM:
    def invoke_structured(self, schema: type[BaseModel], system: str, user: str) -> Any:
        raise AssertionError("skeleton tests must not call an LLM")


DEPS = LLMClientDeps(llm=NoLLM(), model="test/model-20260101", price=PRICE, max_tokens=1000)


def test_budget_exceeded_carries_spent_and_limit() -> None:
    exc = BudgetExceeded(spent_usd=0.14, limit_usd=0.15)
    assert isinstance(exc, Exception)
    assert (exc.spent_usd, exc.limit_usd) == (0.14, 0.15)
    assert "0.1400" in str(exc) and "0.1500" in str(exc)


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
    state = f.planner_state(budget_usd=0.001, llm_calls=[f.llm_call(usd=0.001)])
    guarded_call(state, DEPS, "planner", PlanOut, "sys", "user")
