"""Budget guard at the node boundary, and no raw chat model anywhere in the planner nodes.

Nodes call LLMs only through llm_client (guarded_node_call / guarded_messages_call). A
refused attempt never raises across the node boundary: the update carries the LLMCalls
already made and status BUDGET_EXHAUSTED, so they reach PlannerState.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import typing
from pathlib import Path
from typing import Any, get_type_hints

import contract_factories as f
import planner_fakes as pf
import pytest
import yaml
from langchain_core.language_models import BaseChatModel, BaseLanguageModel
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI
from pydantic import ValidationError

from mlsec_planner.agent.planner import deps as deps_module
from mlsec_planner.agent.planner import nodes
from mlsec_planner.agent.planner.llm_client import (
    LLMClientDeps,
    ToolLLMClientDeps,
    guarded_node_call,
    worst_case_cost,
)
from mlsec_planner.config import SETTINGS_YAML, BudgetConfig, Settings
from mlsec_planner.contracts import PlanOut, RunStatus
from mlsec_planner.llm import (
    ChatStreamingLLM,
    ChatStructuredLLM,
    ChatToolCallingLLM,
    StreamingLLM,
    StructuredLLM,
    ToolCallingLLM,
)

PLANNER_DIR = Path(nodes.__file__).parent

# --------------------------------------------------------------------------- node boundary


def test_budget_smaller_than_one_attempt_records_budget_exhausted() -> None:
    deps, chat = pf.llm_deps([pf.structured_reply(f.plan_out())])
    one_attempt = worst_case_cost(1, deps.max_tokens, deps.price)  # lower bound of one attempt
    state = f.planner_state(budget_usd=one_attempt / 2, llm_calls=[])
    out, update = guarded_node_call(state, deps, "planner", PlanOut, "sys", "user")
    assert out is None
    assert chat.requests == []
    assert update == {"llm_calls": [], "status": RunStatus.BUDGET_EXHAUSTED}


def test_llm_calls_made_before_the_refusal_reach_the_state() -> None:
    """Attempt 1 is billed and fails to parse; the retry no longer fits."""
    deps, chat = pf.llm_deps(
        [pf.unparseable_reply(tokens_in=2000, tokens_out=1000), pf.structured_reply(f.plan_out())]
    )
    state = f.planner_state(budget_usd=0.01, llm_calls=[])
    out, update = guarded_node_call(state, deps, "planner", PlanOut, "sys", "user")
    assert out is None
    assert len(chat.requests) == 1
    assert update["status"] == RunStatus.BUDGET_EXHAUSTED
    [call] = update["llm_calls"]
    assert (call.node, call.tokens_in, call.tokens_out) == ("planner", 2000, 1000)
    # The state reducer for llm_calls is operator.add: the billed attempt is kept.
    merged = state["llm_calls"] + update["llm_calls"]
    assert merged == [call]


def test_llm_failure_becomes_failed_status_with_calls() -> None:
    deps, _ = pf.llm_deps([pf.unparseable_reply()] * 2)
    out, update = guarded_node_call(
        f.planner_state(budget_usd=1.0), deps, "planner", PlanOut, "s", "u"
    )
    assert out is None
    assert update["status"] == RunStatus.FAILED
    assert len(update["llm_calls"]) == 2  # one feedback retry, D30


def test_success_returns_output_and_calls_without_status() -> None:
    deps, _ = pf.llm_deps([pf.structured_reply(f.plan_out())])
    out, update = guarded_node_call(
        f.planner_state(budget_usd=1.0), deps, "planner", PlanOut, "s", "u"
    )
    assert out == f.plan_out()
    assert set(update) == {"llm_calls"}
    assert len(update["llm_calls"]) == 1


# --------------------------------------------------------------------------- no raw chat model

RAW_MODEL_TYPES: tuple[type, ...] = (
    StructuredLLM,
    ToolCallingLLM,
    StreamingLLM,
    ChatStructuredLLM,
    ChatToolCallingLLM,
    ChatStreamingLLM,
    Runnable,
    BaseChatModel,
    BaseLanguageModel,
    ChatOpenAI,
)
RAW_MODEL_FACTORIES = {
    "get_chat_model",
    "get_structured_llm",
    "get_tool_calling_llm",
    "get_streaming_llm",
    "ChatOpenAI",
    "ChatStructuredLLM",
    "ChatToolCallingLLM",
    "ChatStreamingLLM",
}


def _flatten(hint: Any) -> list[Any]:
    out = [hint]
    for arg in typing.get_args(hint):
        out.extend(_flatten(arg))
    return out


def _is_raw_model(hint: Any) -> bool:
    """`hint` is a raw model type: one of RAW_MODEL_TYPES or (non-protocol) a subclass."""
    origin = typing.get_origin(hint) or hint
    if not isinstance(origin, type):
        return False
    return any(
        origin is t or (not getattr(t, "_is_protocol", False) and issubclass(origin, t))
        for t in RAW_MODEL_TYPES
    )


def _deps_classes() -> list[type]:
    return [
        obj
        for obj in vars(deps_module).values()
        if dataclasses.is_dataclass(obj)
        and isinstance(obj, type)
        and obj.__module__ == deps_module.__name__
    ]


def test_deps_hold_no_raw_chat_model() -> None:
    offenders = [
        f"{cls.__name__}.{name}: {hint}"
        for cls in _deps_classes()
        for name, hint in get_type_hints(cls).items()
        if any(_is_raw_model(h) for h in _flatten(hint))
    ]
    assert not offenders, offenders


def test_llm_holding_deps_use_guarded_clients() -> None:
    hints = {cls.__name__: get_type_hints(cls) for cls in _deps_classes()}
    for name in ("PlannerDeps", "JudgeDeps", "DesignerDeps", "CriticDeps"):
        assert hints[name]["llm"] is LLMClientDeps, name
    assert hints["LiteratureWorkerDeps"]["llm"] is ToolLLMClientDeps


def test_node_functions_accept_no_raw_chat_model() -> None:
    funcs = [
        fn
        for fn in vars(nodes).values()
        if inspect.isfunction(fn) and fn.__module__ == nodes.__name__
    ]
    assert funcs
    offenders = [
        f"{fn.__name__}({name}: {hint})"
        for fn in funcs
        for name, hint in get_type_hints(fn).items()
        if any(_is_raw_model(h) for h in _flatten(hint))
    ]
    assert not offenders, offenders


@pytest.mark.parametrize(
    "path",
    sorted(p for p in PLANNER_DIR.glob("*.py") if p.name != "llm_client.py"),
    ids=lambda p: p.name,
)
def test_planner_modules_never_build_a_chat_model(path: Path) -> None:
    """Only callers outside the nodes (graph setup, scripts) build models and wrap them in
    LLMClientDeps; no planner module imports a model factory or a chat model class."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert not (imported & RAW_MODEL_FACTORIES), imported & RAW_MODEL_FACTORIES
    assert not any(name.startswith("langchain_openai") for name in imported)


def test_raw_model_detector_catches_raw_models() -> None:
    assert _is_raw_model(StructuredLLM)
    assert _is_raw_model(ChatOpenAI)
    assert any(_is_raw_model(h) for h in _flatten(StructuredLLM | None))
    assert not _is_raw_model(LLMClientDeps)


# --------------------------------------------------------------------------- budget settings


def test_budget_section_loads_and_is_required() -> None:
    budget = Settings(_env_file=None).budget  # type: ignore[call-arg]
    raw = yaml.safe_load(SETTINGS_YAML.read_text(encoding="utf-8"))["budget"]
    assert budget.model_dump() == raw
    assert Settings.model_fields["budget"].is_required()


@pytest.mark.parametrize("bad", [0.99, 0, 4.01])
def test_token_estimate_factor_bounds(bad: float) -> None:
    with pytest.raises(ValidationError):
        BudgetConfig(token_estimate_factor=bad)


class ProviderDown(Exception):
    """Stands in for a provider SDK error that is not retried."""


def test_llm_failure_logs_node_model_class_and_redacted_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    leak = "401 invalid key sk-or-v1-0123456789abcdef Authorization: Bearer abcdefgh12345 "
    deps, _ = pf.llm_deps([ProviderDown(leak + "x" * 500)])
    with caplog.at_level("WARNING", logger="mlsec_planner.agent.planner.llm_client"):
        out, update = guarded_node_call(
            f.planner_state(budget_usd=1.0), deps, "judge", PlanOut, "s", "u"
        )
    assert out is None and update["status"] == RunStatus.FAILED
    [record] = [r for r in caplog.records if r.levelname == "WARNING"]
    text = record.getMessage()
    assert "judge" in text and deps.model in text and "ProviderDown" in text
    assert "sk-or-v1-0123456789abcdef" not in text and "abcdefgh12345" not in text
    assert "[REDACTED]" in text


def test_failure_reason_is_root_cause_truncated_and_redacted() -> None:
    from mlsec_planner.agent.planner.llm_client import (
        FAILURE_MESSAGE_MAX_CHARS,
        GuardedLLMCallError,
        failure_reason,
    )

    try:
        try:
            raise ProviderDown("api_key=supersecret123 " + "y" * 1000)
        except ProviderDown as cause:
            raise GuardedLLMCallError("LLM call for PlanOut failed (ProviderDown)", []) from cause
    except GuardedLLMCallError as exc:
        cls, message = failure_reason(exc)
    assert cls == "ProviderDown"
    assert len(message) == FAILURE_MESSAGE_MAX_CHARS and message.endswith("...")
    assert "supersecret123" not in message and message.startswith("api_key=[REDACTED]")
