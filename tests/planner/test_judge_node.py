"""Novelty judge node: reference validation, quote check, one judge-level retry, N.

Normalisation cases of quote_matches are covered in tests/contracts/test_quote_match.py and
are not repeated here.
"""

from __future__ import annotations

from typing import Any

import contract_factories as f
import planner_fakes as pf
import pytest
from pydantic import SecretStr

from mlsec_planner.agent.planner import nodes
from mlsec_planner.agent.planner.deps import JudgeDeps
from mlsec_planner.config import Settings
from mlsec_planner.contracts import (
    NoveltyOut,
    RunStatus,
    Source,
    Verdict,
)
from mlsec_planner.events import NullSink

SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]
BAD_QUOTE = "a sentence that appears in none of the passages at all"


def raw_reply(data: dict[str, Any]) -> Any:
    """A provider answer the contract would reject (e.g. unknown references)."""
    msg = pf.structured_reply(f.novelty_out())
    msg.tool_calls[0]["args"] = data
    return msg


def judgement(*quotes: tuple[str, str], **over: Any) -> NoveltyOut:
    cw = f.closest_work_data(quotes=[{"passage_id": p, "quote": q} for p, q in quotes])
    return f.novelty_out(**({"closest_work": [cw]} | over))


def judge_state(**over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "run_id": "run-1",
        "idea": "Does Gen-LRA work against TVAE trained on Adult?",
        "budget_usd": 1.0,
        "pivots": 0,
        "plans": [f.research_plan()],
        "literature": f.merged(papers=[f.paper(f.PAPER_A), f.paper(f.PAPER_B), *extra_papers(3)]),
        "judge_context": f.judge_context(),
        "llm_calls": [],
        "status": RunStatus.RUNNING,
    }
    return data | over


def extra_papers(n: int) -> list[Any]:
    return [f.paper(f"local:extra_{i}") for i in range(n)]


def run(state: dict[str, Any], steps: list[Any]) -> tuple[dict[str, Any], pf.ScriptedChat]:
    llm, chat = pf.llm_deps(steps)
    return nodes.judge_node(state, JudgeDeps(SETTINGS, llm, NullSink(), prompts=pf.PROMPTS)), chat  # type: ignore[arg-type]


GOOD = (f.PASSAGE_A, f.QUOTE_A)
BAD = (f.PASSAGE_A, BAD_QUOTE)


def test_exact_match_verified_without_retry() -> None:
    out, chat = run(judge_state(), [pf.structured_reply(judgement(GOOD))])
    a = out["assessment"]
    assert len(chat.requests) == 1
    assert (a.judge_retries, a.failed_quotes, a.verified) == (0, [], True)
    assert a.label.startswith("Partially done")
    assert len(out["llm_calls"]) == 1
    assert "status" not in out


def test_prompt_spotlights_every_passage() -> None:
    _, chat = run(judge_state(), [pf.structured_reply(judgement(GOOD))])
    system, user = chat.requests[0]
    assert system.content == pf.PROMPTS.load("judge")
    text = str(user.content)
    assert text.count("<<SRC-") == 2 and text.count("<<END-") == 2
    assert f'passage_id="{f.PASSAGE_A}"' in text and f'passage_id="{f.PASSAGE_B}"' in text
    assert f.TEXT_A in text  # wording unchanged, so quotes copied from it match


def assert_retry_shape(chat: pf.ScriptedChat, rejected: NoveltyOut) -> str:
    """system | user | AI (the rejected answer as JSON) | human (retry turn); returns the
    retry turn. The original user message is unchanged, the problems are in the last one."""
    first, second = chat.requests
    assert [type(m).__name__ for m in second] == [
        "SystemMessage",
        "HumanMessage",
        "AIMessage",
        "HumanMessage",
    ]
    assert [m.content for m in second[:2]] == [m.content for m in first]  # byte-identical
    assert NoveltyOut.model_validate_json(str(second[2].content)) == rejected
    return str(second[3].content)


def test_retry_succeeds_after_quote_mismatch() -> None:
    out, chat = run(
        judge_state(),
        [pf.structured_reply(judgement(BAD)), pf.structured_reply(judgement(GOOD))],
    )
    a = out["assessment"]
    assert len(chat.requests) == 2
    assert (a.judge_retries, a.failed_quotes, a.verified) == (1, [], True)
    assert len(out["llm_calls"]) == 2
    retry_turn = assert_retry_shape(chat, judgement(BAD))
    assert BAD_QUOTE in retry_turn  # names the failing quote ...
    assert retry_turn.count("<<SRC-") == 1  # ... inside one spotlighted block


def test_retry_fails_verdict_unverified() -> None:
    out, chat = run(
        judge_state(),
        [pf.structured_reply(judgement(BAD)), pf.structured_reply(judgement(BAD))],
    )
    a = out["assessment"]
    assert len(chat.requests) == 2  # at most one judge-level retry
    assert a.judge_retries == 1
    assert [q.quote for q in a.failed_quotes] == [BAD_QUOTE]
    assert not a.verified
    assert "UNVERIFIED" in a.label
    assert "status" not in out  # the run goes on; the critic shows it at Gate 2


def test_partial_failure_keeps_valid_quotes() -> None:
    both = judgement(GOOD, BAD)
    out, _ = run(judge_state(), [pf.structured_reply(both), pf.structured_reply(both)])
    a = out["assessment"]
    assert [q.quote for q in a.failed_quotes] == [BAD_QUOTE]
    assert a.verified
    assert "UNVERIFIED" not in a.label


def test_invalid_reference_then_valid_answer() -> None:
    unknown = f.novelty_out_data(
        closest_work=[f.closest_work_data(paper_id="local:not_in_context")]
    )
    out, chat = run(judge_state(), [raw_reply(unknown), pf.structured_reply(judgement(GOOD))])
    assert out["assessment"].judge_retries == 1
    rejected = NoveltyOut.model_validate(unknown)  # the answer with the unknown reference
    assert "local:not_in_context" in assert_retry_shape(chat, rejected)


def test_invalid_reference_twice_fails_the_run() -> None:
    unknown = f.novelty_out_data(
        closest_work=[f.closest_work_data(paper_id="local:not_in_context")]
    )
    out, chat = run(judge_state(), [raw_reply(unknown), raw_reply(unknown)])
    assert len(chat.requests) == 2
    assert "assessment" not in out
    assert out["status"] == RunStatus.FAILED
    assert len(out["llm_calls"]) == 2


def test_budget_refused_retry_keeps_first_answer() -> None:
    """Attempt 1 (~0.005 worst case, fits 0.011) costs 0.008 and has a bad quote; the retry
    (another ~0.005) no longer fits."""
    llm_reply = pf.structured_reply(judgement(BAD), tokens_in=4000, tokens_out=1000)
    out, chat = run(
        judge_state(budget_usd=0.011), [llm_reply, pf.structured_reply(judgement(GOOD))]
    )
    assert len(chat.requests) == 1
    a = out["assessment"]
    assert a.judge_retries == 0
    assert [q.quote for q in a.failed_quotes] == [BAD_QUOTE]
    assert out["status"] == RunStatus.BUDGET_EXHAUSTED
    assert len(out["llm_calls"]) == 1


def test_budget_refused_first_call_has_no_assessment() -> None:
    out, chat = run(judge_state(budget_usd=1e-6), [pf.structured_reply(judgement(GOOD))])
    assert chat.requests == []
    assert out == {"llm_calls": [], "status": RunStatus.BUDGET_EXHAUSTED}


def test_no_prior_work_counts_judged_papers_and_lists_failed_sources() -> None:
    nothing = f.novelty_out(verdict=Verdict.NO_PRIOR_WORK_FOUND, closest_work=[], confidence="high")
    literature = f.merged(
        papers=[f.paper(f.PAPER_A), f.paper(f.PAPER_B), *extra_papers(3)],
        sources_ok=[Source.LOCAL_KB],
        sources_failed=[Source.SEMANTIC_SCHOLAR],
    )
    out, _ = run(judge_state(literature=literature), [pf.structured_reply(nothing)])
    a = out["assessment"]
    assert a.judged_paper_ids == [f.PAPER_A, f.PAPER_B]
    assert (a.n_papers_judged, a.n_papers_retrieved) == (2, 5)
    assert a.confidence == "medium"  # decision 1 cap with a failed source
    assert a.judgement.confidence == "high"  # the LLM's answer is kept as returned
    assert a.label == (
        "No prior work found among 2 papers judged, from 5 retrieved "
        "(sources: local_kb; unavailable: semantic_scholar)"
    )


@pytest.mark.parametrize("failed", [[], [Source.ARXIV]])
def test_confidence_unchanged_otherwise(failed: list[Source]) -> None:
    literature = f.merged(
        papers=[f.paper(f.PAPER_A), f.paper(f.PAPER_B), *extra_papers(3)], sources_failed=failed
    )
    high = judgement(GOOD, confidence="high")
    out, _ = run(judge_state(literature=literature), [pf.structured_reply(high)])
    assert out["assessment"].confidence == "high"  # only 'not found' is capped


def test_assessment_tagged_with_current_pivot() -> None:
    state = judge_state(pivots=1, plans=[f.research_plan(), f.research_plan(pivot=1)])
    out, _ = run(state, [pf.structured_reply(judgement(GOOD))])
    assert out["assessment"].pivot == 1


# ------------------------------------------------ v1.3: verdict / uncovered_dimension conflict

CONFLICT = {"uncovered_dimension": "none"}  # with verdict partially_done (the default)
CONSISTENT = {"verdict": Verdict.ALREADY_DONE, "uncovered_dimension": "none"}


def run_with_events(
    state: dict[str, Any], steps: list[Any]
) -> tuple[dict[str, Any], pf.ScriptedChat, list[dict[str, Any] | None]]:
    metas: list[dict[str, Any] | None] = []

    class Sink(NullSink):
        def step_finished(self, step_id: str, output: Any, metadata: Any = None) -> None:
            if step_id == "judge":
                metas.append(metadata)

    llm, chat = pf.llm_deps(steps)
    deps = JudgeDeps(SETTINGS, llm, Sink(), prompts=pf.PROMPTS)  # type: ignore[arg-type]
    return nodes.judge_node(state, deps), chat, metas


def test_conflict_triggers_the_single_retry_with_a_problem_line() -> None:
    out, chat, metas = run_with_events(
        judge_state(),
        [pf.structured_reply(judgement(GOOD, **CONFLICT)), pf.structured_reply(judgement(GOOD))],
    )
    assert len(chat.requests) == 2
    assert "uncovered_dimension is 'none'" in assert_retry_shape(chat, judgement(GOOD, **CONFLICT))
    a = out["assessment"]
    assert a.judge_retries == 1
    assert a.judgement.dimension_conflict() is None
    assert metas[-1]["dimension_conflict"] is None  # resolved: nothing recorded


def test_surviving_conflict_keeps_the_verdict_and_is_recorded_in_the_event() -> None:
    out, chat, metas = run_with_events(
        judge_state(),
        [
            pf.structured_reply(judgement(GOOD, **CONFLICT)),
            pf.structured_reply(judgement(GOOD, **CONFLICT)),
        ],
    )
    assert len(chat.requests) == 2  # still at most one retry
    a = out["assessment"]
    assert a.judgement.verdict == Verdict.PARTIALLY_DONE  # no forced flip
    assert a.verified
    assert "uncovered_dimension is 'none'" in metas[-1]["dimension_conflict"]
    assert "status" not in out


def test_already_done_with_a_dimension_is_a_conflict_too() -> None:
    bad = {"verdict": Verdict.ALREADY_DONE, "uncovered_dimension": "target"}
    out, chat, _ = run_with_events(
        judge_state(),
        [
            pf.structured_reply(judgement(GOOD, **bad)),
            pf.structured_reply(judgement(GOOD, **CONSISTENT)),
        ],
    )
    assert len(chat.requests) == 2
    assert "already_done" in assert_retry_shape(chat, judgement(GOOD, **bad))
    assert out["assessment"].judgement.dimension_conflict() is None


def test_consistent_answer_has_no_retry_and_no_record() -> None:
    out, chat, metas = run_with_events(
        judge_state(), [pf.structured_reply(judgement(GOOD, **CONSISTENT))]
    )
    assert len(chat.requests) == 1
    assert metas[-1]["dimension_conflict"] is None
    assert out["assessment"].judge_retries == 0


def test_quote_failure_and_conflict_share_the_single_retry() -> None:
    out, chat, _ = run_with_events(
        judge_state(),
        [pf.structured_reply(judgement(BAD, **CONFLICT)), pf.structured_reply(judgement(GOOD))],
    )
    assert len(chat.requests) == 2  # one retry for both problems
    retry_text = assert_retry_shape(chat, judgement(BAD, **CONFLICT))
    assert BAD_QUOTE in retry_text  # the quote problem line
    assert "uncovered_dimension is 'none'" in retry_text  # the conflict problem line
    a = out["assessment"]
    assert (a.judge_retries, a.failed_quotes, a.verified) == (1, [], True)
