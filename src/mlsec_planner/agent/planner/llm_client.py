"""Budget-guarded LLM calls for the planner nodes.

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

import json
import logging
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Protocol

import tiktoken
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel

from mlsec_planner.config import ModelPrice, Settings
from mlsec_planner.contracts import LLMCall, PlannerState, RunStatus, WorkerTask, spent_usd
from mlsec_planner.events import FAILURE_KEY, FAILURE_LLM_ERROR, FAILURE_REPLAY_MISS
from mlsec_planner.llm import (
    AttemptHooks,
    AttemptRefused,
    LLMCallError,
    ReplayMissError,
    Role,
    content_text,
    get_structured_llm,
    get_tool_calling_llm,
)
from mlsec_planner.llm_replay import ReplayStore, RunReplayStore, StagedReplayStore
from mlsec_planner.models import TokenUsage

logger = logging.getLogger(__name__)

TOKEN_ENCODING = "o200k_base"
TokenCounter = Callable[[str], int]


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

    def __init__(
        self, message: str, llm_calls: Sequence[LLMCall], parsing_error: str | None = None
    ) -> None:
        super().__init__(message, parsing_error)
        self.llm_calls = list(llm_calls)


class GuardedReplayMissError(GuardedLLMCallError, ReplayMissError):
    """Demo-mode replay found no recording for a step (friendly text in str())."""


class HookableStructuredLLM(Protocol):
    """StructuredLLM whose retry loop accepts AttemptHooks (llm.ChatStructuredLLM)."""

    def invoke_structured[T: BaseModel](
        self,
        schema: type[T],
        system: str,
        user: str,
        *,
        hooks: AttemptHooks | None = None,
        history: Sequence[BaseMessage] = (),
    ) -> tuple[T, TokenUsage]: ...


class HookableToolCallingLLM(Protocol):
    """ToolCallingLLM whose retry loop accepts AttemptHooks (llm.ChatToolCallingLLM)."""

    def invoke_messages(
        self, messages: Sequence[BaseMessage], *, hooks: AttemptHooks | None = None
    ) -> AIMessage: ...


@lru_cache(maxsize=1)
def _encoding() -> tiktoken.Encoding:
    """Loaded on first use (tiktoken downloads and caches the file once)."""
    return tiktoken.get_encoding(TOKEN_ENCODING)


def token_estimator(factor: float) -> TokenCounter:
    """Upper-bound prompt-token estimate: o200k_base count x `factor`, rounded up."""
    if factor < 1.0:
        raise ValueError("token_estimate_factor must be >= 1 (the guard must not undercount)")

    def count(text: str) -> int:
        return math.ceil(len(_encoding().encode(text, disallowed_special=())) * factor)

    return count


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
    count_tokens: TokenCounter  # prompt-token upper bound (token_estimator)

    @classmethod
    def from_settings(
        cls, settings: Settings, llm: HookableStructuredLLM, model: str
    ) -> LLMClientDeps:
        """Price from models.prices, output cap from llm.max_tokens, token estimate factor
        from budget.token_estimate_factor."""
        price, max_tokens = _price_and_cap(settings, model)
        return cls(
            llm=llm,
            model=model,
            price=price,
            max_tokens=max_tokens,
            count_tokens=token_estimator(settings.budget.token_estimate_factor),
        )


@dataclass
class ToolLLMClientDeps:
    """LLMClientDeps for the literature worker's tool-bound model."""

    llm: HookableToolCallingLLM
    model: str
    price: ModelPrice
    max_tokens: int
    count_tokens: TokenCounter
    # JSON of the tool schemas bound to `llm`; sent with every step, so counted every step.
    tool_schemas_json: str

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        llm: HookableToolCallingLLM,
        model: str,
        tools: Sequence[Any] = (),
    ) -> ToolLLMClientDeps:
        """`tools` must be the same tools `llm` is bound to."""
        price, max_tokens = _price_and_cap(settings, model)
        return cls(
            llm=llm,
            model=model,
            price=price,
            max_tokens=max_tokens,
            count_tokens=token_estimator(settings.budget.token_estimate_factor),
            tool_schemas_json=tool_schemas_json(tools),
        )


# --------------------------------------------------------------------------- factories
# The only place in the planner that builds chat models. Nodes receive the result via deps.


def _fallback_settings(settings: Settings, model: str) -> Settings:
    """`settings`, or a copy without a fallback model if planner.use_fallback_model is off.

    llm.py adds no fallback when the fallback model equals the primary one.
    """
    if settings.planner.use_fallback_model:
        return settings
    models = settings.models.model_copy(update={"fallback": model})
    return settings.model_copy(update={"models": models})


def structured_client(
    settings: Settings,
    role: Role,
    store: ReplayStore | StagedReplayStore | RunReplayStore | None = None,
) -> LLMClientDeps:
    """Guarded structured-output client for the `role` model (planner: main, judge: judge)."""
    model: str = getattr(settings.models, role)
    llm = get_structured_llm(role, _fallback_settings(settings, model), store)
    return LLMClientDeps.from_settings(settings, llm, model)


def tool_client(
    settings: Settings,
    role: Role,
    tools: Sequence[Any],
    model: str | None = None,
    store: ReplayStore | StagedReplayStore | RunReplayStore | None = None,
) -> ToolLLMClientDeps:
    """Guarded tool-calling client for the `role` model (or `model` if given, e.g. a bake-off
    candidate; it needs a price in models.prices), bound to `tools`."""
    model = model or getattr(settings.models, role)
    llm = get_tool_calling_llm(role, tools, _fallback_settings(settings, model), store=store)
    return ToolLLMClientDeps.from_settings(settings, llm, model, tools)


def tool_schemas_json(tools: Sequence[Any]) -> str:
    """The tool definitions as the provider receives them (OpenAI function format)."""
    return json.dumps([convert_to_openai_tool(t) for t in tools], sort_keys=True)


def worst_case_cost(prompt_tokens: int, max_tokens: int, price: ModelPrice) -> float:
    """Upper bound in USD for ONE attempt: every prompt token at price.usd_per_1m_in plus
    max_tokens at price.usd_per_1m_out (both per 1M tokens). Retries are not multiplied in:
    each attempt is checked on its own, right before it is sent.
    """
    return (prompt_tokens * price.usd_per_1m_in + max_tokens * price.usd_per_1m_out) / 1e6


MICRO_USD_PER_USD = 1_000_000


def micro_usd(usd: float) -> int:
    """USD as integer micro-dollars: round(usd * 1_000_000). Every budget comparison goes
    through fits_budget, so float error never turns an exactly fitting cost into a refusal.
    """
    return round(usd * MICRO_USD_PER_USD)


def fits_budget(spent_usd: float, cost_usd: float, limit_usd: float) -> bool:
    """spent + cost <= limit, compared in integer micro-dollars (decision log D18)."""
    return micro_usd(spent_usd + cost_usd) <= micro_usd(limit_usd)


def usage_cost(usage: TokenUsage, price: ModelPrice) -> float:
    """USD of one attempt from its reported usage, at list price (no cache discount)."""
    return (
        usage.input_tokens * price.usd_per_1m_in + usage.output_tokens * price.usd_per_1m_out
    ) / 1e6


def _run_guarded[R](
    invoke: Callable[[AttemptHooks], R],
    *,
    spent_before: float,
    limit: float,
    attempt_cost: float,
    node: str,
    model: str,
    price: ModelPrice,
) -> tuple[R, list[LLMCall]]:
    """Shared per-attempt check and recording of guarded_call / guarded_messages_call."""
    calls: list[LLMCall] = []

    def before(attempt: int) -> None:
        spent = spent_before + sum(c.usd for c in calls)
        if not fits_budget(spent, attempt_cost, limit):
            logger.info("%s: attempt %d refused by the budget guard", node, attempt)
            raise BudgetExceeded(spent, limit, calls)

    def after(attempt: int, usage: TokenUsage, latency_s: float) -> None:
        calls.append(
            LLMCall(
                node=node,
                model=model,
                tokens_in=usage.input_tokens,
                tokens_out=usage.output_tokens,
                usd=usage_cost(usage, price),
                latency_s=max(0.0, latency_s),
            )
        )

    try:
        return invoke(AttemptHooks(before=before, after=after)), calls
    except BudgetExceeded:
        raise
    except ReplayMissError as exc:
        raise GuardedReplayMissError(str(exc), calls) from exc
    except LLMCallError as exc:
        raise GuardedLLMCallError(str(exc), calls, exc.parsing_error) from exc


def guarded_call[T: BaseModel](
    state: PlannerState,
    deps: LLMClientDeps,
    node: str,
    schema: type[T],
    system: str,
    user: str,
    history: Sequence[BaseMessage] = (),
) -> tuple[T, list[LLMCall]]:
    """Hard stop: no single attempt may push the run over state["budget_usd"].

    Counts the prompt tokens of (system, user, history) for deps.model once, then calls
    deps.llm.invoke_structured(schema, system, user, hooks=..., history=...) with AttemptHooks
    (`history`, optional prior turns, is counted in the prompt tokens and passed on only when
    non-empty):
    - before each attempt: spent = contracts.spent_usd(state) + usd of this call's earlier
      attempts; raise BudgetExceeded(spent, limit, llm_calls so far) when
      spent + worst_case_cost(prompt_tokens, deps.max_tokens, deps.price) > limit (in
      micro-dollars, see fits_budget). That
      attempt is then never sent (a refused first attempt means no request at all).
    - after each attempt: record one LLMCall (node, model, tokens of that attempt, usd from
      its reported usage, latency).
    Returns the parsed output and one LLMCall per attempt. An LLMCallError from the wrapper
    is re-raised as GuardedLLMCallError carrying the LLMCalls of all attempts made.

    The prompt-token count includes the JSON schema of `schema`: the wrapper sends it as the
    function definition of the structured-output call.
    """
    prompt_tokens = structured_prompt_tokens(deps, schema, system, user, history)

    def invoke(hooks: AttemptHooks) -> T:
        # `history` is only passed when given, so callers and fakes without it are unchanged
        extra: dict[str, Any] = {"history": history} if history else {}
        out, _usage = deps.llm.invoke_structured(schema, system, user, hooks=hooks, **extra)
        return out

    return _run_guarded(
        invoke,
        spent_before=spent_usd(state),
        limit=state.get("budget_usd", 0.0),
        attempt_cost=worst_case_cost(prompt_tokens, deps.max_tokens, deps.price),
        node=node,
        model=deps.model,
        price=deps.price,
    )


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
    prompt_tokens = messages_prompt_tokens(deps, messages)

    def invoke(hooks: AttemptHooks) -> AIMessage:
        return deps.llm.invoke_messages(messages, hooks=hooks)

    return _run_guarded(
        invoke,
        spent_before=spent_usd,
        limit=task.budget_usd_remaining,
        attempt_cost=worst_case_cost(prompt_tokens, deps.max_tokens, deps.price),
        node=node,
        model=deps.model,
        price=deps.price,
    )


def structured_prompt_tokens(
    deps: LLMClientDeps,
    schema: type[BaseModel],
    system: str,
    user: str,
    history: Sequence[BaseMessage] = (),
) -> int:
    """Prompt-token estimate of one structured call: system, user, `history` turns and the
    output schema (sent as the function definition). Used by guarded_call and budget_guard."""
    schema_json = json.dumps(convert_to_openai_tool(schema), sort_keys=True)
    parts = [system, user, *(content_text(m.content) for m in history), schema_json]
    return deps.count_tokens("\n".join(parts))


def messages_prompt_tokens(deps: ToolLLMClientDeps, messages: Sequence[BaseMessage]) -> int:
    """Prompt-token estimate of one tool-calling step: messages plus bound tool schemas."""
    return deps.count_tokens(_messages_text(messages) + "\n" + deps.tool_schemas_json)


def _messages_text(messages: Sequence[BaseMessage]) -> str:
    """Everything of `messages` that is sent as prompt text: contents and tool calls."""
    parts: list[str] = []
    for m in messages:
        parts.append(content_text(m.content))
        if isinstance(m, AIMessage) and m.tool_calls:
            parts.append(json.dumps(m.tool_calls, sort_keys=True, default=str))
    return "\n".join(parts)


# --------------------------------------------------------------------------- node boundary

StateUpdate = dict[str, Any]


class NodeUpdate(dict[str, Any]):
    """A StateUpdate that remembers why a guarded call failed (`failure`: FAILURE_* value
    from events, None otherwise). It is a plain dict for LangGraph; the node reads
    `failure_meta` to put the reason into its step_finished metadata."""

    failure: str | None = None


def failure_meta(update: StateUpdate | None) -> dict[str, Any]:
    """step_finished metadata for a failed guarded call: {} unless `update` carries one."""
    failure = getattr(update, "failure", None)
    return {FAILURE_KEY: failure} if failure else {}


FAILURE_MESSAGE_MAX_CHARS = 300

_SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),  # OpenRouter / OpenAI style keys
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{8,}"),
    re.compile(r"(?i)\b(api[_-]?key|authorization|token)(\s*[=:]\s*)[^\s,;&\"']+"),
)


def redact_secrets(text: str) -> str:
    """Replace anything that looks like an API key or bearer token with [REDACTED]."""
    text = _SECRET_PATTERNS[0].sub("[REDACTED]", text)
    text = _SECRET_PATTERNS[1].sub("Bearer [REDACTED]", text)
    return _SECRET_PATTERNS[2].sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", text)


def failure_reason(exc: BaseException) -> tuple[str, str]:
    """(exception class, message) of the root cause of an LLM failure after retries, the
    message redacted and truncated to FAILURE_MESSAGE_MAX_CHARS (decision log D21)."""
    root = exc
    while root.__cause__ is not None:
        root = root.__cause__
    message = redact_secrets(" ".join(str(root).split()))
    if len(message) > FAILURE_MESSAGE_MAX_CHARS:
        message = message[: FAILURE_MESSAGE_MAX_CHARS - 3] + "..."
    return type(root).__name__, message


def guarded_node_call[T: BaseModel](
    state: PlannerState,
    deps: LLMClientDeps,
    node: str,
    schema: type[T],
    system: str,
    user: str,
    history: Sequence[BaseMessage] = (),
) -> tuple[T | None, StateUpdate]:
    """`guarded_call` for use inside a node: never raises across the node boundary.

    Returns (output, update). `update` always carries the LLMCalls of every attempt made.
    On BudgetExceeded the output is None and the update sets status BUDGET_EXHAUSTED; on an
    LLM failure after retries it is None, the update sets status FAILED and the root cause
    (node, model, exception class, redacted message <= 300 chars) is logged as a warning;
    LLMCall has no outcome field and PlannerState no warnings key. The node returns
    the update as is (plus its own keys) so the graph can route to the writer.
    """
    try:
        out, calls = guarded_call(state, deps, node, schema, system, user, history)
    except BudgetExceeded as exc:
        return None, {"llm_calls": exc.llm_calls, "status": RunStatus.BUDGET_EXHAUSTED}
    except GuardedLLMCallError as exc:
        cls, message = failure_reason(exc)
        logger.warning(
            "%s: LLM call failed after retries (model %s): %s: %s", node, deps.model, cls, message
        )
        failed = NodeUpdate(llm_calls=exc.llm_calls, status=RunStatus.FAILED)
        failed.failure = (
            FAILURE_REPLAY_MISS if isinstance(exc, GuardedReplayMissError) else FAILURE_LLM_ERROR
        )
        return None, failed
    return out, {"llm_calls": calls}
