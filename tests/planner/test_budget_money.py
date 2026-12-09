"""Budget comparisons in integer micro-dollars (decision log D18).

"Fits exactly" always passes and "one micro-dollar less" always fails, whatever float
rounding the sums produce. Both the per-attempt hard stop (guarded_call /
guarded_messages_call) and the phase guard (nodes.budget_guard) use fits_budget.
"""

from __future__ import annotations

import random

import contract_factories as f
import planner_fakes as pf
import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from mlsec_planner.agent.planner.llm_client import (
    BudgetExceeded,
    fits_budget,
    guarded_call,
    guarded_messages_call,
    messages_prompt_tokens,
    micro_usd,
    structured_prompt_tokens,
    worst_case_cost,
)
from mlsec_planner.contracts import PlanOut

ONE_MICRO = 1e-6


def money_pairs(n: int = 5000) -> list[tuple[float, float]]:
    """(spent, estimate) pairs: arbitrary floats and whole micro-dollar amounts, 0..$5."""
    rng = random.Random(20261209)
    pairs: list[tuple[float, float]] = [(0.01, 0.011326), (0.1, 0.2), (0.0, 0.0), (0.3, 0.6)]
    for _ in range(n):
        pairs.append((rng.uniform(0, 5), rng.uniform(0, 1)))
        pairs.append((rng.randrange(5_000_000) / 1e6, rng.randrange(1_000_000) / 1e6))
    return pairs


def test_float_sum_is_what_broke_before() -> None:
    assert (0.01 + 0.011326) - 0.01 < 0.011326  # the original failure on main
    assert fits_budget(0.01, 0.011326, 0.01 + 0.011326)


def test_fits_exactly_and_not_one_micro_dollar_less() -> None:
    for spent, estimate in money_pairs():
        limit = spent + estimate
        assert fits_budget(spent, estimate, limit), (spent, estimate)
        assert not fits_budget(spent, estimate, limit - ONE_MICRO), (spent, estimate)
        assert fits_budget(spent, estimate, limit + ONE_MICRO), (spent, estimate)


def test_micro_usd_rounds_to_integers() -> None:
    assert micro_usd(0.1 + 0.2) == 300_000
    assert micro_usd(0.0000004) == 0
    assert isinstance(micro_usd(1.5), int)


def test_guarded_call_attempt_that_fits_exactly_is_sent() -> None:
    deps, chat = pf.llm_deps([pf.structured_reply(f.plan_out())])
    cost = worst_case_cost(
        structured_prompt_tokens(deps, PlanOut, "s", "u"), deps.max_tokens, deps.price
    )
    spent = [f.llm_call(usd=0.01)]
    state = f.planner_state(budget_usd=0.01 + cost, llm_calls=spent)
    guarded_call(state, deps, "planner", PlanOut, "s", "u")
    assert len(chat.requests) == 1


def test_guarded_call_one_micro_dollar_short_is_refused() -> None:
    deps, chat = pf.llm_deps([pf.structured_reply(f.plan_out())])
    cost = worst_case_cost(
        structured_prompt_tokens(deps, PlanOut, "s", "u"), deps.max_tokens, deps.price
    )
    spent = [f.llm_call(usd=0.01)]
    state = f.planner_state(budget_usd=0.01 + cost - ONE_MICRO, llm_calls=spent)
    with pytest.raises(BudgetExceeded):
        guarded_call(state, deps, "planner", PlanOut, "s", "u")
    assert chat.requests == []


@pytest.mark.parametrize(("delta", "sent"), [(0.0, True), (-ONE_MICRO, False)])
def test_guarded_messages_call_exact_fit(delta: float, sent: bool) -> None:
    deps, chat = pf.tool_llm_deps([pf.final_answer()], tool_schemas_json='[{"name": "s"}]')
    msgs = [SystemMessage(content="s"), HumanMessage(content="u")]
    cost = worst_case_cost(messages_prompt_tokens(deps, msgs), deps.max_tokens, deps.price)
    task = f.worker_task(budget_usd_remaining=0.01 + cost + delta)
    if sent:
        guarded_messages_call(task, 0.01, deps, "literature_worker", msgs)
    else:
        with pytest.raises(BudgetExceeded):
            guarded_messages_call(task, 0.01, deps, "literature_worker", msgs)
    assert len(chat.requests) == (1 if sent else 0)
