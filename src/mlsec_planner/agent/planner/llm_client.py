"""Budget-guarded LLM calls for the planner nodes (skeleton).

Every planner LLM call goes through `guarded_call`, which wraps the existing llm.py call path
(StructuredLLM.invoke_structured). It refuses a call that could push the run over its budget
and turns the token usage into an LLMCall record. Nodes catch BudgetExceeded and set status
BUDGET_EXHAUSTED.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from mlsec_planner.contracts import LLMCall, PlannerState
from mlsec_planner.llm import StructuredLLM


class ModelPrice(BaseModel):
    """Price of one model in USD per token."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    usd_per_input_token: float = Field(ge=0)
    usd_per_output_token: float = Field(ge=0)


class BudgetExceeded(Exception):
    """A call was refused because it could exceed the run budget."""

    def __init__(self, spent_usd: float, limit_usd: float) -> None:
        super().__init__(f"run budget exhausted: spent ${spent_usd:.4f} of ${limit_usd:.4f}")
        self.spent_usd = spent_usd
        self.limit_usd = limit_usd


@dataclass
class LLMClientDeps:
    llm: StructuredLLM
    model: str  # dated model id from config/settings.yaml
    price: ModelPrice
    max_tokens: int  # output cap sent with the request (llm.max_tokens)


def worst_case_cost(prompt_tokens: int, max_tokens: int, price: ModelPrice) -> float:
    """Upper bound in USD for one request: every prompt token at the input price plus
    max_tokens at the output price.
    """
    raise NotImplementedError


def guarded_call[T: BaseModel](
    state: PlannerState,
    deps: LLMClientDeps,
    node: str,
    schema: type[T],
    system: str,
    user: str,
) -> tuple[T, LLMCall]:
    """Count the prompt tokens of (system, user) for deps.model. Raise BudgetExceeded
    (spent = contracts.spent_usd(state), limit = state["budget_usd"]) when
    spent + worst_case_cost(prompt_tokens, deps.max_tokens, deps.price) > limit; the LLM is
    then never called. Otherwise call deps.llm.invoke_structured(schema, system, user) and
    return the parsed output with an LLMCall (node, model, tokens, actual usd from the
    reported usage, latency). LLMCallError propagates unchanged.
    """
    raise NotImplementedError
