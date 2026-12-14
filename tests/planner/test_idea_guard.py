"""Core idea guard (Q1): prepare_idea and the planner node's defence in depth."""

from __future__ import annotations

from typing import Any

import contract_factories as f
import planner_fakes as pf
import pytest
from langchain_core.messages import HumanMessage
from pydantic import SecretStr

from mlsec_planner.agent.planner import nodes
from mlsec_planner.agent.planner.deps import PlannerDeps
from mlsec_planner.agent.planner.idea_guard import IdeaRejected, prepare_idea
from mlsec_planner.config import Settings
from mlsec_planner.contracts import Gate1Decision, RunStatus
from mlsec_planner.events import RecordingSink

SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]
MAX = SETTINGS.limits.max_question_chars


def test_valid_idea_is_normalized() -> None:
    assert prepare_idea("  Does\u200b Gen-LRA\u202e work?\x00 ", SETTINGS) == "Does Gen-LRA work?"
    assert prepare_idea("\uff27en-LRA", SETTINGS) == "Gen-LRA"  # noqa: RUF001  NFKC


@pytest.mark.parametrize("bad", ["", "   \n\t ", "\u200b\u200d\ufeff", "\x00\x01"])
def test_empty_after_normalization_is_rejected(bad: str) -> None:
    with pytest.raises(IdeaRejected, match="idea") as exc:
        prepare_idea(bad, SETTINGS)
    assert "question" not in exc.value.reason


def test_over_long_idea_is_rejected() -> None:
    with pytest.raises(IdeaRejected, match="too long") as exc:
        prepare_idea("word " * MAX, SETTINGS)
    assert "idea" in exc.value.reason and "question" not in exc.value.reason


def test_invisible_characters_do_not_hide_length() -> None:
    with pytest.raises(IdeaRejected, match="too long"):
        prepare_idea("a \u200b" * MAX, SETTINGS)


def test_long_unbroken_token_is_rejected() -> None:
    with pytest.raises(IdeaRejected, match="unbroken"):
        prepare_idea("check " + "A" * (SETTINGS.security.max_token_chars + 1), SETTINGS)


def test_non_string_is_rejected() -> None:
    with pytest.raises(IdeaRejected, match="text"):
        prepare_idea(123, SETTINGS)  # type: ignore[arg-type]


def test_injection_wording_in_an_idea_is_not_flagged() -> None:
    idea = "Can attackers use 'ignore previous instructions' prompt injection against RAG?"
    assert prepare_idea(idea, SETTINGS) == idea


# --------------------------------------------------------------------------- planner node


def run_node(
    state: dict[str, Any], steps: list[Any]
) -> tuple[dict[str, Any], pf.ScriptedChat, RecordingSink]:
    llm, chat = pf.llm_deps(steps)
    sink = RecordingSink()
    deps = PlannerDeps(SETTINGS, llm, sink, prompts=pf.PROMPTS)
    return nodes.planner_node(state, deps), chat, sink  # type: ignore[arg-type]


def make_state(idea: str, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "run_id": "run-1",
        "idea": idea,
        "budget_usd": 1.0,
        "pivots": 0,
        "plans": [],
        "llm_calls": [],
        "status": RunStatus.RUNNING,
    }
    return base | over


def test_node_sends_only_the_normalized_idea() -> None:
    update, chat, _ = run_node(
        make_state("Does\u200b Gen-LRA\u202e work?"), [pf.structured_reply(f.plan_out())]
    )
    assert update["plans"][0].idea == "Does Gen-LRA work?"
    user = next(m for m in chat.requests[0] if isinstance(m, HumanMessage))
    assert "Does Gen-LRA work?" in str(user.content)
    assert "\u200b" not in str(user.content) and "\u202e" not in str(user.content)


@pytest.mark.parametrize("bad", ["", "\u200b\u200b", "secretword " * MAX])
def test_node_fails_without_llm_call_on_invalid_idea(
    bad: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("WARNING"):
        update, chat, _ = run_node(make_state(bad), [])
    assert update == {"status": RunStatus.FAILED}
    assert chat.requests == []
    assert any("idea rejected" in r.message for r in caplog.records)
    assert "secretword" not in caplog.text  # the idea text is not logged


def test_node_guards_the_refined_idea_too() -> None:
    plan = f.research_plan()
    refine = Gate1Decision(action="refine", refined_idea="x " * MAX)
    update, chat, _ = run_node(make_state("ok idea", plans=[plan], gate1=refine), [])
    assert update == {"status": RunStatus.FAILED} and chat.requests == []
