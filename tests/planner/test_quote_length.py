"""Quote length rules (20..500 chars, Chris 2026-12-11) in the shared quote check, the judge
node and the critic re-check. Quotes here match their passage verbatim, so only length decides.
"""

from __future__ import annotations

from typing import Any

import contract_factories as f
import planner_fakes as pf
import pytest
from pydantic import SecretStr

from mlsec_planner.agent.planner import critic_checks as cc
from mlsec_planner.agent.planner import nodes
from mlsec_planner.agent.planner.deps import JudgeDeps
from mlsec_planner.agent.planner.quote_check import quote_failure_reason
from mlsec_planner.config import Settings
from mlsec_planner.contracts import NoveltyOut, RunStatus, Verdict
from mlsec_planner.events import NullSink

SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]
LONG_TEXT = "".join(f"{i:03d}x" for i in range(400))  # 1600 chars, no whitespace
TOO_SHORT = "shorter than 20 characters"
TOO_LONG = "longer than 500 characters"

CASES = [
    (19, TOO_SHORT),
    (20, None),
    (500, None),
    (501, TOO_LONG),
    (1000, TOO_LONG),
]


def q(n: int) -> str:
    s = LONG_TEXT[:n]
    assert len(s) == n
    return s


def ctx() -> Any:
    return f.judge_context(passages=[f.passage(text=LONG_TEXT), f.passage(f.PASSAGE_B, f.PAPER_B)])


@pytest.mark.parametrize(("n", "why"), CASES)
def test_shared_function_boundaries(n: int, why: str | None) -> None:
    assert quote_failure_reason(q(n), LONG_TEXT) == why


def test_length_comes_before_verbatim() -> None:
    assert quote_failure_reason("x" * 600, LONG_TEXT) == TOO_LONG
    assert quote_failure_reason("x" * 30, LONG_TEXT) == "not found verbatim"


def judgement(n: int) -> NoveltyOut:
    cw = f.closest_work_data(quotes=[{"passage_id": f.PASSAGE_A, "quote": q(n)}])
    return f.novelty_out(closest_work=[cw])


def judge_state() -> dict[str, Any]:
    return {
        "run_id": "run-1",
        "idea": "Does Gen-LRA work against TVAE trained on Adult?",
        "budget_usd": 1.0,
        "pivots": 0,
        "plans": [f.research_plan()],
        "literature": f.merged(papers=[f.paper(f.PAPER_A), f.paper(f.PAPER_B)]),
        "judge_context": ctx(),
        "llm_calls": [],
        "status": RunStatus.RUNNING,
    }


def retry_turn(chat: pf.ScriptedChat) -> str:
    """The last message of the retry request (system | user | AI | human); the first two are
    the original request, unchanged."""
    first, second = chat.requests
    assert [type(m).__name__ for m in second] == [
        "SystemMessage",
        "HumanMessage",
        "AIMessage",
        "HumanMessage",
    ]
    assert [m.content for m in second[:2]] == [m.content for m in first]
    return str(second[3].content)


def run(steps: list[Any]) -> tuple[dict[str, Any], pf.ScriptedChat]:
    llm, chat = pf.llm_deps(steps)
    deps = JudgeDeps(SETTINGS, llm, NullSink(), prompts=pf.PROMPTS)  # type: ignore[arg-type]
    return nodes.judge_node(judge_state(), deps), chat


@pytest.mark.parametrize(("n", "why"), CASES)
def test_judge_length_boundaries(n: int, why: str | None) -> None:
    ok = pf.structured_reply(judgement(20))
    out, chat = run([pf.structured_reply(judgement(n)), ok])
    a = out["assessment"]
    if why is None:
        assert len(chat.requests) == 1 and a.failed_quotes == [] and a.judge_retries == 0
    else:
        assert len(chat.requests) == 2  # the one judge retry
        retry_user = retry_turn(chat)
        assert f"quote {why}" in retry_user
        assert a.judge_retries == 1 and a.failed_quotes == []


@pytest.mark.parametrize(("n", "why"), [c for c in CASES if c[1]])
def test_judge_still_failing_lands_in_failed_quotes(n: int, why: str) -> None:
    bad = pf.structured_reply(judgement(n))
    out, chat = run([bad, bad])
    a = out["assessment"]
    assert len(chat.requests) == 2
    assert [x.quote for x in a.failed_quotes] == [q(n)]
    assert "UNVERIFIED" in a.label


def test_long_quote_is_truncated_in_the_problem_line() -> None:
    _, chat = run([pf.structured_reply(judgement(600)), pf.structured_reply(judgement(20))])
    retry_user = retry_turn(chat)
    assert f'longer than 500 characters: "{q(80)}..."' in retry_user


def test_600_char_quote_parses_and_ends_in_failed_quotes() -> None:
    assert len(judgement(600).closest_work[0].quotes[0].quote) == 600  # no parse failure
    bad = pf.structured_reply(judgement(600))
    out, _ = run([bad, bad])
    assert out["assessment"].failed_quotes[0].quote == q(600)


def critic_assessment(n: int) -> Any:
    cw = f.closest_work_data(quotes=[{"passage_id": f.PASSAGE_A, "quote": q(n)}])
    return f.assessment(judgement=f.novelty_out(verdict=Verdict.PARTIALLY_DONE, closest_work=[cw]))


@pytest.mark.parametrize(("n", "why"), CASES)
def test_critic_recheck_length_boundaries(n: int, why: str | None) -> None:
    out = cc.check_quote_match(critic_assessment(n), ctx())
    if why is None:
        assert out == []
    else:
        ids = [x.message.split(":")[0] for x in out]
        assert ids == ["Q1", "Q3", "Q2"]  # same rows as a non-matching quote
        q1 = out[0]
        assert q1.severity == "blocker" and why in q1.message
        assert q(80) not in q1.message  # never the quote text
