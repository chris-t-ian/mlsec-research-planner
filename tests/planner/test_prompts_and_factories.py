"""Prompt files/templates and the planner's LLM factories (fallback toggle)."""

from __future__ import annotations

from pathlib import Path

import contract_factories as f
import pytest
from langchain_core.runnables import RunnableWithFallbacks
from pydantic import SecretStr

from mlsec_planner.agent.planner import prompt_files
from mlsec_planner.agent.planner.deps import BudgetGuardDeps
from mlsec_planner.agent.planner.llm_client import structured_client, tool_client
from mlsec_planner.agent.planner.messages import judge_prompt, judge_retry_message, worker_prompt
from mlsec_planner.agent.planner.prompt_files import (
    DRAFT_MARKER,
    PromptFiles,
    load_prompt,
    prompt_path,
    render_prompt,
)
from mlsec_planner.config import Settings
from mlsec_planner.contracts import SearchRequest

SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]


@pytest.fixture
def prompts_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(prompt_files, "PROMPTS_DIR", tmp_path)
    return tmp_path


@pytest.mark.parametrize("name", ["planner", "planner_user", "planner_prior_work"])
def test_planner_prompt_files_exist(name: str) -> None:
    assert prompt_path(name).is_file()
    assert load_prompt(name)


def test_draft_marker_is_never_sent(prompts_dir: Path) -> None:
    (prompts_dir / "x.md").write_text(f"{DRAFT_MARKER}\nHello.\n", encoding="utf-8")
    assert load_prompt("x") == "Hello."
    (prompts_dir / "y.md").write_text("Final prompt.\n", encoding="utf-8")
    assert load_prompt("y") == "Final prompt."


def test_render_is_single_pass(prompts_dir: Path) -> None:
    (prompts_dir / "t.md").write_text('A: {a}\nB: {b}\nJSON: {"k": 1}\n', encoding="utf-8")
    out = render_prompt("t", a="value with {b} inside", b="bee")
    assert out == 'A: value with {b} inside\nB: bee\nJSON: {"k": 1}'


def test_render_refuses_a_dropped_placeholder(prompts_dir: Path) -> None:
    (prompts_dir / "t.md").write_text("Only {a}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="idea"):
        render_prompt("t", a="x", idea="the idea")


def test_real_planner_templates_have_their_placeholders() -> None:
    user = render_prompt("planner_user", idea="IDEA-TEXT", prior_work="PRIOR-WORK")
    assert "IDEA-TEXT" in user and "PRIOR-WORK" in user
    prior = render_prompt("planner_prior_work", verdict="already_done", blocks="BLOCKS")
    assert "already_done" in prior and "BLOCKS" in prior


def test_shipped_templates_accept_what_the_code_passes() -> None:
    """Interface only (file exists, placeholders present), never the wording Chris edits."""
    shipped = PromptFiles()
    system, user = judge_prompt(shipped, f.research_plan(), f.judge_context())
    assert system and f.TEXT_A in user and f.research_plan().idea in user
    turn = judge_retry_message(shipped, ["PROBLEM-X"])  # the retry turn only, no user prefix
    assert "PROBLEM-X" in turn and "<<SRC-" in turn and f.TEXT_A not in turn
    q = f.sub_question()
    system, user = worker_prompt(shipped, q)
    assert system and q.question in user


def test_prompt_files_injection_point(tmp_path: Path) -> None:
    (tmp_path / "worker.md").write_text("SYS\n", encoding="utf-8")
    (tmp_path / "worker_user.md").write_text("Q={question} S={search_queries}\n", encoding="utf-8")
    q = f.sub_question()
    system, user = worker_prompt(PromptFiles(tmp_path), q)
    assert system == "SYS" and user == f"Q={q.question} S=- " + "\n- ".join(q.search_queries)
    assert PromptFiles().directory == prompt_files.PROMPTS_DIR  # default: shipped prompts
    assert BudgetGuardDeps.__dataclass_fields__["prompts"].default_factory is PromptFiles


def _settings(use_fallback: bool) -> Settings:
    planner = SETTINGS.planner.model_copy(update={"use_fallback_model": use_fallback})
    return SETTINGS.model_copy(update={"planner": planner})


def test_factories_add_fallback_when_enabled() -> None:
    prices = {
        **SETTINGS.models.prices,
        "test/fallback-model": SETTINGS.models.prices[SETTINGS.models.main],
    }
    models = SETTINGS.models.model_copy(
        update={"fallback": "test/fallback-model", "prices": prices}
    )
    enabled = _settings(True).model_copy(update={"models": models})
    deps = structured_client(enabled, "main")
    assert isinstance(deps.llm._model, RunnableWithFallbacks)  # type: ignore[attr-defined]
    assert deps.model == SETTINGS.models.main
    assert deps.price == SETTINGS.models.prices[SETTINGS.models.main]


def test_factories_drop_fallback_when_disabled() -> None:
    s = _settings(False)
    deps = structured_client(s, "judge")
    assert not isinstance(deps.llm._model, RunnableWithFallbacks)  # type: ignore[attr-defined]
    assert deps.model == SETTINGS.models.judge
    tools = tool_client(s, "main", [SearchRequest])
    assert not isinstance(tools.llm._model, RunnableWithFallbacks)  # type: ignore[attr-defined]
    assert "SearchRequest" in tools.tool_schemas_json
    # The caller's settings are not changed.
    assert s.models.fallback == SETTINGS.models.fallback


def test_no_fallback_model_configured_adds_none_even_when_enabled() -> None:
    models = SETTINGS.models.model_copy(update={"fallback": None})
    s = _settings(True).model_copy(update={"models": models})
    assert not isinstance(structured_client(s, "main").llm._model, RunnableWithFallbacks)  # type: ignore[attr-defined]
    assert not isinstance(tool_client(s, "main", []).llm._model, RunnableWithFallbacks)  # type: ignore[attr-defined]


def _runnable_model_name(client: object) -> str:
    """model_name of the ChatOpenAI inside a tool client's runnable (not the deps label)."""
    bound = client.llm._model.bound  # type: ignore[attr-defined]
    return bound.model_name  # type: ignore[no-any-return]


def test_tool_client_runnable_uses_the_candidate_model() -> None:
    candidate = "cand/worker-20260101"
    prices = {**SETTINGS.models.prices, candidate: SETTINGS.models.price_for(SETTINGS.models.main)}
    models = SETTINGS.models.model_copy(update={"prices": prices})
    s = SETTINGS.model_copy(update={"models": models})
    with_candidate = tool_client(s, "main", [SearchRequest], candidate)
    assert with_candidate.model == candidate
    assert _runnable_model_name(with_candidate) == candidate
    assert with_candidate.llm.model_name == candidate  # type: ignore[attr-defined]
    without = tool_client(s, "main", [SearchRequest])
    assert _runnable_model_name(without) == s.models.main
