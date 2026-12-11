"""Budget guard (llm_client): per-attempt hard stop, LLMCall records, deps from settings."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import contract_factories as f
import planner_fakes as pf
import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from pydantic import BaseModel, ValidationError

from mlsec_planner.agent.planner import llm_client
from mlsec_planner.agent.planner.llm_client import (
    BudgetExceeded,
    GuardedLLMCallError,
    LLMClientDeps,
    ToolLLMClientDeps,
    guarded_call,
    guarded_messages_call,
    token_estimator,
    worst_case_cost,
)
from mlsec_planner.config import ModelPrice, Settings
from mlsec_planner.contracts import PlanOut
from mlsec_planner.llm import AttemptHooks, AttemptRefused, LLMCallError

SETTINGS = Settings(_env_file=None)  # type: ignore[call-arg]
PRICE = ModelPrice(usd_per_1m_in=1.0, usd_per_1m_out=4.0)


class NoLLM:
    def invoke_structured(
        self, schema: type[BaseModel], system: str, user: str, *, hooks: AttemptHooks | None = None
    ) -> Any:
        raise AssertionError("skeleton tests must not call an LLM")

    def invoke_messages(
        self, messages: Sequence[BaseMessage], *, hooks: AttemptHooks | None = None
    ) -> AIMessage:
        raise AssertionError("skeleton tests must not call an LLM")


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
        ModelPrice(usd_per_1m_in=-1.0, usd_per_1m_out=0.0)


def test_deps_read_price_and_cap_from_settings() -> None:
    model = SETTINGS.models.judge
    deps = LLMClientDeps.from_settings(SETTINGS, NoLLM(), model)
    assert deps.price == SETTINGS.models.prices[model]
    assert deps.max_tokens == SETTINGS.llm.max_tokens
    tool = ToolLLMClientDeps.from_settings(SETTINGS, NoLLM(), SETTINGS.models.main)
    assert tool.price == SETTINGS.models.prices[SETTINGS.models.main]


def test_deps_refuse_unpriced_model_and_missing_cap() -> None:
    with pytest.raises(KeyError, match="no entry"):
        LLMClientDeps.from_settings(SETTINGS, NoLLM(), "unknown/model-20260101")
    no_cap = SETTINGS.model_copy(
        update={"llm": SETTINGS.llm.model_copy(update={"max_tokens": None})}
    )
    with pytest.raises(ValueError, match="max_tokens"):
        LLMClientDeps.from_settings(no_cap, NoLLM(), SETTINGS.models.main)


def test_worst_case_cost() -> None:
    # 2000 in at $1/1M + 1000 out at $4/1M
    assert worst_case_cost(prompt_tokens=2000, max_tokens=1000, price=PRICE) == pytest.approx(0.006)


def test_guarded_call_within_budget() -> None:
    deps, chat = pf.llm_deps([pf.structured_reply(f.plan_out(), tokens_in=100, tokens_out=50)])
    out, calls = guarded_call(f.planner_state(budget_usd=1.0), deps, "planner", PlanOut, "s", "u")
    assert out == f.plan_out()
    assert len(chat.requests) == 1
    assert len(calls) == 1
    call = calls[0]
    assert (call.node, call.model, call.tokens_in, call.tokens_out) == (
        "planner",
        pf.MODEL,
        100,
        50,
    )
    assert call.usd == pytest.approx((100 * 1.0 + 50 * 4.0) / 1e6)


def test_guarded_call_over_budget() -> None:
    """Refused before the first attempt: no request at all."""
    deps, chat = pf.llm_deps([pf.structured_reply(f.plan_out())])
    state = f.planner_state(budget_usd=0.001, llm_calls=[f.llm_call(usd=0.001)])
    with pytest.raises(BudgetExceeded) as info:
        guarded_call(state, deps, "planner", PlanOut, "sys", "user")
    assert chat.requests == []
    assert info.value.llm_calls == []
    assert info.value.spent_usd == pytest.approx(0.001)
    assert info.value.limit_usd == 0.001


def test_guarded_call_checks_budget_before_each_retry() -> None:
    """A retry whose worst case no longer fits is refused; the first attempt's LLMCall is
    carried by BudgetExceeded."""
    # Attempt 1 (fits: ~0.005 worst case) costs 0.006 and fails to parse; retry would need
    # another ~0.005 on top -> over 0.01.
    deps, chat = pf.llm_deps(
        [pf.unparseable_reply(tokens_in=2000, tokens_out=1000), pf.structured_reply(f.plan_out())]
    )
    state = f.planner_state(budget_usd=0.01, llm_calls=[])
    with pytest.raises(BudgetExceeded) as info:
        guarded_call(state, deps, "planner", PlanOut, "sys", "user")
    assert len(chat.requests) == 1
    assert len(info.value.llm_calls) == 1
    assert info.value.llm_calls[0].usd == pytest.approx(0.006)
    assert info.value.spent_usd == pytest.approx(0.006)


def test_guarded_call_returns_one_llm_call_per_attempt() -> None:
    deps, chat = pf.llm_deps(
        [
            pf.unparseable_reply(tokens_in=10, tokens_out=5),
            pf.structured_reply(f.plan_out(), tokens_in=20, tokens_out=7),
        ]
    )
    out, calls = guarded_call(f.planner_state(budget_usd=1.0), deps, "planner", PlanOut, "s", "u")
    assert out == f.plan_out()
    assert len(chat.requests) == 2
    assert [(c.tokens_in, c.tokens_out) for c in calls] == [(10, 5), (20, 7)]


def test_guarded_call_failure_carries_every_attempt() -> None:
    deps, _ = pf.llm_deps([pf.unparseable_reply(tokens_in=10, tokens_out=5)] * 2)
    with pytest.raises(GuardedLLMCallError) as info:
        guarded_call(f.planner_state(budget_usd=1.0), deps, "planner", PlanOut, "s", "u")
    assert len(info.value.llm_calls) == 2  # one feedback retry (D30)
    assert "PlanOut" in str(info.value)


def test_guarded_call_counts_prior_spend_of_the_run() -> None:
    """spent = contracts.spent_usd(state): earlier calls of the run count against the limit."""
    deps, chat = pf.llm_deps([pf.structured_reply(f.plan_out())])
    fresh = f.planner_state(budget_usd=0.01, llm_calls=[])
    guarded_call(fresh, deps, "planner", PlanOut, "s", "u")  # fits on a fresh run
    deps, chat = pf.llm_deps([pf.structured_reply(f.plan_out())])
    spent = f.planner_state(budget_usd=0.01, llm_calls=[f.llm_call(usd=0.008)])
    with pytest.raises(BudgetExceeded):
        guarded_call(spent, deps, "planner", PlanOut, "s", "u")
    assert chat.requests == []


def test_guarded_messages_call_within_worker_share() -> None:
    reply = AIMessage(content="done", usage_metadata=pf.usage(30, 10))  # type: ignore[arg-type]
    deps, chat = pf.tool_llm_deps([reply])
    task = f.worker_task(budget_usd_remaining=0.05)
    out, calls = guarded_messages_call(task, 0.0, deps, "literature_worker", MESSAGES)
    assert out.content == "done"
    assert len(chat.requests) == 1
    assert [(c.node, c.tokens_in, c.tokens_out) for c in calls] == [("literature_worker", 30, 10)]


def test_guarded_messages_call_over_worker_share() -> None:
    """The worker's own spend counts against its share, not the whole run budget."""
    deps, chat = pf.tool_llm_deps([AIMessage(content="never sent")])
    task = f.worker_task(budget_usd_remaining=0.001)
    with pytest.raises(BudgetExceeded) as info:
        guarded_messages_call(task, 0.001, deps, "literature_worker", MESSAGES)
    assert chat.requests == []
    assert info.value.limit_usd == 0.001


def test_guarded_messages_call_counts_tool_schemas() -> None:
    """Tool schemas are sent with every step, so they count toward the worst case."""
    task = f.worker_task(budget_usd_remaining=0.005)
    small, _ = pf.tool_llm_deps([AIMessage(content="ok", usage_metadata=pf.usage(1, 1))])  # type: ignore[arg-type]
    guarded_messages_call(task, 0.0, small, "literature_worker", MESSAGES)  # ~0.004: fits
    big, chat = pf.tool_llm_deps([AIMessage(content="ok")], tool_schemas_json="x" * 8000)
    with pytest.raises(BudgetExceeded):  # +2000 prompt tokens = +0.002: no longer fits
        guarded_messages_call(task, 0.0, big, "literature_worker", MESSAGES)
    assert chat.requests == []


def test_guarded_messages_call_counts_earlier_tool_calls() -> None:
    """Earlier AIMessage tool calls in the history are prompt text too."""
    seen: list[str] = []

    def count(text: str) -> int:
        seen.append(text)
        return 1

    deps, _ = pf.tool_llm_deps([AIMessage(content="ok")], count_tokens=count)
    call = AIMessage(
        content="", tool_calls=[{"name": "search", "args": {"query": "gen-lra"}, "id": "t1"}]
    )
    task = f.worker_task(budget_usd_remaining=0.05)
    guarded_messages_call(task, 0.0, deps, "literature_worker", [*MESSAGES, call])
    assert "gen-lra" in seen[0]


def test_token_estimator_applies_factor(monkeypatch: pytest.MonkeyPatch) -> None:
    class Words:
        def encode(self, text: str, disallowed_special: Any = ()) -> list[int]:
            return [0] * len(text.split())

    monkeypatch.setattr(llm_client, "_encoding", lambda: Words())
    assert token_estimator(1.25)("a b c d") == 5
    assert token_estimator(1.0)("a b c") == 3
    assert token_estimator(1.25)("a") == 2  # rounded up
    with pytest.raises(ValueError):
        token_estimator(0.9)


def test_tool_deps_from_settings_record_tool_schemas() -> None:
    from mlsec_planner.contracts import SearchRequest

    deps = ToolLLMClientDeps.from_settings(
        SETTINGS, NoLLM(), SETTINGS.models.main, tools=[SearchRequest]
    )
    assert "SearchRequest" in deps.tool_schemas_json
    assert "max_results" in deps.tool_schemas_json


def test_guarded_call_without_history_sends_no_history_argument() -> None:
    """Fakes and callers that predate `history` must keep working unchanged."""
    seen: list[dict[str, Any]] = []

    class Recording(NoLLM):
        def invoke_structured(self, schema: Any, system: str, user: str, **kwargs: Any) -> Any:
            seen.append(kwargs)
            return f.plan_out(), None

    deps = LLMClientDeps(
        llm=Recording(),
        model=pf.MODEL,
        price=PRICE,
        max_tokens=1000,
        count_tokens=lambda t: 1,
    )
    guarded_call(f.planner_state(budget_usd=1.0), deps, "planner", PlanOut, "s", "u")
    assert set(seen[0]) == {"hooks"}
    guarded_call(
        f.planner_state(budget_usd=1.0),
        deps,
        "planner",
        PlanOut,
        "s",
        "u",
        [AIMessage(content="a")],
    )
    assert [m.content for m in seen[1]["history"]] == ["a"]


def test_guarded_call_budget_check_counts_the_history_tokens() -> None:
    history = [AIMessage(content="x" * 40_000), HumanMessage(content="fix it")]  # ~10k tokens
    state = f.planner_state(budget_usd=0.0045, llm_calls=[])  # fits without the history
    deps, chat = pf.llm_deps([pf.structured_reply(f.plan_out())])
    guarded_call(state, deps, "planner", PlanOut, "s", "u")
    deps, chat = pf.llm_deps([pf.structured_reply(f.plan_out())])
    with pytest.raises(BudgetExceeded):
        guarded_call(state, deps, "planner", PlanOut, "s", "u", history)
    assert chat.requests == []


def test_history_reaches_the_model_after_system_and_user() -> None:
    deps, chat = pf.llm_deps([pf.structured_reply(f.plan_out())])
    history = [AIMessage(content="old"), HumanMessage(content="again")]
    guarded_call(f.planner_state(budget_usd=1.0), deps, "planner", PlanOut, "s", "u", history)
    assert [m.content for m in chat.requests[0]] == ["s", "u", "old", "again"]
