"""Budget-guarded LLM calls for the planner nodes (skeleton).

Every planner LLM call goes through this module: structured calls through `guarded_call`
(ChatStructuredLLM.invoke_structured), the literature worker's tool-calling steps through
`guarded_messages_call` (ChatToolCallingLLM.invoke_messages). Both hook into the wrapper's
retry loop with llm.AttemptHooks: the budget is checked before EACH attempt, retries
included, and every attempt becomes one LLMCall record.

Split of responsibilities:
- This module is the HARD STOP. No single attempt is sent if it could push spending over
  the limit. A node that catches BudgetExceeded keeps the LLMCalls it carries, sets status
  BUDGET_EXHAUSTED and returns; the graph then routes to the writer.
- nodes.budget_guard is the GRACEFUL checkpoint before each phase: it skips a phase that
  would not fit the remaining budget, so a run usually ends with a partial report before
  the hard stop is ever hit.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel

from mlsec_planner.config import ModelPrice, Settings
from mlsec_planner.contracts import LLMCall, PlannerState, WorkerTask
from mlsec_planner.llm import AttemptHooks, AttemptRefused, LLMCallError
from mlsec_planner.models import TokenUsage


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


class HookableToolCallingLLM(Protocol):
    """ToolCallingLLM whose retry loop accepts AttemptHooks (llm.ChatToolCallingLLM)."""

    def invoke_messages(
        self, messages: Sequence[BaseMessage], *, hooks: AttemptHooks | None = None
    ) -> AIMessage: ...


def _price_and_cap(settings: Settings, model: str) -> tuple[ModelPrice, int]:
    max_tokens = settings.llm.max_tokens
    if max_tokens is None:
        raise ValueError("llm.max_tokens must be set: the budget guard needs an output cap")
    return settings.models.price_for(model), max_tokens


@dataclass
class LLMClientDeps:
    llm: HookableStructuredLLM
    model: str  # dated model id from config/settings.yaml
    price: ModelPrice  # settings.models.prices[model]
    max_tokens: int  # output cap sent with the request (llm.max_tokens)

    @classmethod
    def from_settings(
        cls, settings: Settings, llm: HookableStructuredLLM, model: str
    ) -> LLMClientDeps:
        """Price from models.prices, output cap from llm.max_tokens."""
        price, max_tokens = _price_and_cap(settings, model)
        return cls(llm=llm, model=model, price=price, max_tokens=max_tokens)


@dataclass
class ToolLLMClientDeps:
    """LLMClientDeps for the literature worker's tool-bound model."""

    llm: HookableToolCallingLLM
    model: str
    price: ModelPrice
    max_tokens: int

    @classmethod
    def from_settings(
        cls, settings: Settings, llm: HookableToolCallingLLM, model: str
    ) -> ToolLLMClientDeps:
        price, max_tokens = _price_and_cap(settings, model)
        return cls(llm=llm, model=model, price=price, max_tokens=max_tokens)


def worst_case_cost(prompt_tokens: int, max_tokens: int, price: ModelPrice) -> float:
    """Upper bound in USD for ONE attempt: every prompt token at price.usd_per_1m_in plus
    max_tokens at price.usd_per_1m_out (both per 1M tokens). Retries are not multiplied in:
    each attempt is checked on its own, right before it is sent.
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


def guarded_messages_call(
    task: WorkerTask,
    spent_usd: float,
    deps: ToolLLMClientDeps,
    node: str,
    messages: Sequence[BaseMessage],
) -> tuple[AIMessage, list[LLMCall]]:
    """Hard stop for one tool-calling step of a literature worker.

    The worker calls this once per step of its loop and passes `spent_usd`, the usd of all
    LLMCalls it made so far for `task`. The limit is task.budget_usd_remaining, the worker's
    share of the run budget (see routing.worker_sends), so parallel workers cannot overshoot
    together. Same per-attempt check and records as `guarded_call`: before each attempt,
    raise BudgetExceeded(spent, limit, llm_calls so far) when
    spent + worst_case_cost(prompt_tokens of `messages` incl. tool schemas, deps.max_tokens,
    deps.price) > limit. Returns the AIMessage and one LLMCall per attempt; LLMCallError is
    re-raised as GuardedLLMCallError.
    """
    raise NotImplementedError
