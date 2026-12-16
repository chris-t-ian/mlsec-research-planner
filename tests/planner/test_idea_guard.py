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
    assert prepare_idea("\uff27en-LRA", SETTINGS) == "Gen-LRA"  # NFKC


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
        update, chat, sink = run_node(make_state(bad), [])
    assert update == {"status": RunStatus.FAILED}
    [done] = [e for e in sink.events if e.kind == "step_finished"]
    assert done.data["step_id"] == "planner" and done.data["output"] is None
    assert set(done.data["metadata"]) == {"status", "reason"}
    assert done.data["metadata"]["status"] == str(RunStatus.FAILED)
    assert "idea" in done.data["metadata"]["reason"]
    assert chat.requests == []
    assert any("idea rejected" in r.message for r in caplog.records)
    assert "secretword" not in caplog.text  # the idea text is not logged


def test_node_guards_the_refined_idea_too() -> None:
    plan = f.research_plan()
    refine = Gate1Decision(action="refine", refined_idea="x " * MAX)
    update, chat, _ = run_node(make_state("ok idea", plans=[plan], gate1=refine), [])
    assert update == {"status": RunStatus.FAILED} and chat.requests == []


BIDI_IDEA = "Does\u200b Gen-LRA\u202e work against\u2060 TVAE?"
CLEAN_IDEA = "Does Gen-LRA work against TVAE?"


def test_planner_returns_the_normalized_idea_for_state() -> None:
    update, _, _ = run_node(make_state(BIDI_IDEA), [pf.structured_reply(f.plan_out())])
    assert update["idea"] == CLEAN_IDEA


def test_no_later_llm_call_or_report_sees_the_raw_idea() -> None:
    """Planner -> state merge -> critic O3 and writer: the zero-width and bidi characters
    reach no LLM call and not the stored report idea."""
    from mlsec_planner.agent.planner.deps import CriticDeps, WriterDeps
    from mlsec_planner.events import NullSink

    update, planner_chat, _ = run_node(make_state(BIDI_IDEA), [pf.structured_reply(f.plan_out())])
    state = make_state(BIDI_IDEA, design=f.design(), assessment=f.assessment()) | update
    llm, critic_chat = pf.critic_llm_deps([pf.overclaim_reply()])
    critic_deps = CriticDeps(SETTINGS, llm, NullSink(), prompts=pf.PROMPTS)
    nodes.critic_node(state, critic_deps)  # type: ignore[arg-type]
    writer = nodes.writer_node(state, WriterDeps(SETTINGS, NullSink()))  # type: ignore[arg-type]
    requests = [*planner_chat.requests, *critic_chat.requests]
    assert len(requests) == 2
    for messages in requests:
        text = "\n".join(str(m.content) for m in messages)
        assert CLEAN_IDEA in text
        assert not any(ch in text for ch in "\u200b\u202e\u2060")
    assert writer["report"].idea == CLEAN_IDEA


FOLDED = "Does a local likelihood-ratio MIA beat DCR attacks on synthetic tabular data from TVAE?"


def test_whitespace_runs_collapse_to_one_space() -> None:
    pasted = (
        "  Does a local likelihood-ratio MIA beat\n    DCR attacks on synthetic\ttabular  data"
        "\r\n\n  from TVAE?" + chr(0xA0) + chr(0x2003) + " "
    )
    assert prepare_idea(pasted, SETTINGS) == FOLDED
    assert prepare_idea("a\tb\n\n  c", SETTINGS) == "a b c"


def test_collapse_leaves_single_line_ideas_unchanged() -> None:
    """Existing recordings keep their keys: an idea without internal whitespace runs gets
    exactly what validate_input alone returned before the collapse step."""
    from mlsec_planner.security.input_validation import validate_input

    old = validate_input(FOLDED, MAX, SETTINGS.security.max_token_chars)
    assert old.ok and prepare_idea(FOLDED, SETTINGS) == old.text == FOLDED


def test_dev_yaml_idea_keeps_its_key_and_pasted_form_matches() -> None:
    from pathlib import Path

    from mlsec_planner.benchmark.novelty import agent_input, load_benchmark
    from mlsec_planner.security.input_validation import validate_input

    root = Path(__file__).resolve().parents[2]
    items = load_benchmark(root / "benchmarks/novelty/dev.yaml")
    folded = agent_input(next(i for i in items if i.id == "dev-01"))
    old = validate_input(folded, MAX, SETTINGS.security.max_token_chars).text
    assert prepare_idea(folded, SETTINGS) == old
    pasted = "\n    ".join(old.split(" "))  # every space became a line break plus indentation
    assert prepare_idea(pasted, SETTINGS) == old


def test_node_stores_and_sends_the_collapsed_idea() -> None:
    state = make_state("Does  Gen-LRA\n   work?")
    update, chat, _ = run_node(state, [pf.structured_reply(f.plan_out())])
    assert update["idea"] == update["plans"][0].idea == "Does Gen-LRA work?"
    user = next(m for m in chat.requests[0] if isinstance(m, HumanMessage))
    assert "Does Gen-LRA work?" in str(user.content)
