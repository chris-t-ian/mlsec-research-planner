"""Budget-guarded LLM calls for the planner nodes (skeleton).

Every planner LLM call goes through `guarded_call`, which wraps the llm.py call path
(ChatStructuredLLM.invoke_structured) and hooks into its retry loop with llm.AttemptHooks.
The budget is checked before EACH attempt, retries included, and every attempt becomes one
LLMCall record. Nodes catch BudgetExceeded and set status BUDGET_EXHAUSTED.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from mlsec_planner.contracts import LLMCall, PlannerState
from mlsec_planner.llm import AttemptHooks, AttemptRefused, LLMCallError
from mlsec_planner.models import TokenUsage


class ModelPrice(BaseModel):
    """Price of one model in USD per token."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    usd_per_input_token: float = Field(ge=0)
    usd_per_output_token: float = Field(ge=0)


class BudgetExceeded(AttemptRefused):
    """An attempt was refused because it could exceed the budget.

    `spent_usd` includes the attempts already made in this call; their records are in
    `llm_calls` so the node can still append them to state.
    """

    def __init__(
        self, spent_usd: float, limit_usd: float, llm_calls: Sequence[LLMCall] = ()
    ) -> None:
        super().__init__(f"run budget exhausted: spent ${spent_usd:.4f} of ${limit_usd:.4f}")
        self.spent_usd = spent_usd
        self.limit_usd = limit_usd
        self.llm_calls = list(llm_calls)


class GuardedLLMCallError(LLMCallError):
    """LLMCallError after retries, carrying one LLMCall per attempt made (failed attempts
    can still be billed). Still an LLMCallError for callers that catch that.
    """

    def __init__(self, message: str, llm_calls: Sequence[LLMCall]) -> None:
        super().__init__(message)
        self.llm_calls = list(llm_calls)


class HookableStructuredLLM(Protocol):
    """StructuredLLM whose retry loop accepts AttemptHooks (llm.ChatStructuredLLM)."""

    def invoke_structured[T: BaseModel](
        self, schema: type[T], system: str, user: str, *, hooks: AttemptHooks | None = None
    ) -> tuple[T, TokenUsage]: ...


@dataclass
class LLMClientDeps:
    llm: HookableStructuredLLM
    model: str  # dated model id from config/settings.yaml
    price: ModelPrice
    max_tokens: int  # output cap sent with the request (llm.max_tokens)


def worst_case_cost(prompt_tokens: int, max_tokens: int, price: ModelPrice) -> float:
    """Upper bound in USD for ONE attempt: every prompt token at the input price plus
    max_tokens at the output price. Retries are not multiplied in: each attempt is checked
    on its own, right before it is sent.
    """
    raise NotImplementedError


def guarded_call[T: BaseModel](
    state: PlannerState,
    deps: LLMClientDeps,
    node: str,
    schema: type[T],
    system: str,
    user: str,
) -> tuple[T, list[LLMCall]]:
    """Hard stop: no single attempt may push the run over state["budget_usd"].

    Counts the prompt tokens of (system, user) for deps.model once, then calls
    deps.llm.invoke_structured(schema, system, user, hooks=...) with AttemptHooks:
    - before each attempt: spent = contracts.spent_usd(state) + usd of this call's earlier
      attempts; raise BudgetExceeded(spent, limit, llm_calls so far) when
      spent + worst_case_cost(prompt_tokens, deps.max_tokens, deps.price) > limit. That
      attempt is then never sent (a refused first attempt means no request at all).
    - after each attempt: record one LLMCall (node, model, tokens of that attempt, usd from
      its reported usage, latency).
    Returns the parsed output and one LLMCall per attempt. An LLMCallError from the wrapper
    is re-raised as GuardedLLMCallError carrying the LLMCalls of all attempts made.
    """
    raise NotImplementedError
