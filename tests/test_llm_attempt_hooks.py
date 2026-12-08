"""ChatStructuredLLM and ChatToolCallingLLM run AttemptHooks around every attempt of their
retry loops (no network)."""

from __future__ import annotations

from typing import Any

import httpx
import openai
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from mlsec_planner.llm import (
    AttemptHooks,
    AttemptRefused,
    ChatStructuredLLM,
    ChatToolCallingLLM,
    LLMCallError,
)
from mlsec_planner.models import TokenUsage

REQUEST = httpx.Request("POST", "https://example.invalid/v1/chat/completions")


class Answer(BaseModel):
    text: str


class FakeChatModel:
    """with_structured_output returns canned raw outputs, one per attempt."""

    def __init__(self, outputs: list[dict[str, Any] | Exception]) -> None:
        self.outputs = outputs
        self.invocations = 0

    def with_structured_output(self, schema: Any, **kwargs: Any) -> RunnableLambda:
        def _invoke(_: Any) -> dict[str, Any]:
            self.invocations += 1
            out = self.outputs.pop(0)
            if isinstance(out, Exception):
                raise out
            return out

        return RunnableLambda(_invoke)


def _raw(tokens_in: int, tokens_out: int) -> AIMessage:
    return AIMessage(
        content="",
        usage_metadata={
            "input_tokens": tokens_in,
            "output_tokens": tokens_out,
            "total_tokens": tokens_in + tokens_out,
        },
    )


BAD = {"raw": _raw(10, 1), "parsed": None, "parsing_error": ValueError("bad json")}
GOOD = {"raw": _raw(20, 2), "parsed": Answer(text="ok"), "parsing_error": None}


class Recorder:
    def __init__(self, refuse_at: int | None = None) -> None:
        self.events: list[tuple[Any, ...]] = []
        self.refuse_at = refuse_at

    def before(self, attempt: int) -> None:
        self.events.append(("before", attempt))
        if attempt == self.refuse_at:
            raise AttemptRefused(f"no attempt {attempt}")

    def after(self, attempt: int, usage: TokenUsage, latency_s: float) -> None:
        assert latency_s >= 0
        self.events.append(("after", attempt, usage.input_tokens, usage.output_tokens))

    def hooks(self) -> AttemptHooks:
        return AttemptHooks(before=self.before, after=self.after)


def test_hooks_wrap_every_attempt_with_its_own_usage() -> None:
    rec = Recorder()
    llm = ChatStructuredLLM(FakeChatModel([BAD, GOOD]), max_attempts=3, backoff_s=0)  # type: ignore[arg-type]
    parsed, usage = llm.invoke_structured(Answer, "sys", "user", hooks=rec.hooks())
    assert parsed == Answer(text="ok")
    assert usage == TokenUsage(input_tokens=30, output_tokens=3, total_tokens=33)
    assert rec.events == [
        ("before", 1),
        ("after", 1, 10, 1),
        ("before", 2),
        ("after", 2, 20, 2),
    ]


def test_refusal_before_a_retry_stops_unchanged_and_sends_nothing() -> None:
    rec = Recorder(refuse_at=2)
    model = FakeChatModel([BAD, GOOD])
    llm = ChatStructuredLLM(model, max_attempts=3, backoff_s=0)  # type: ignore[arg-type]
    with pytest.raises(AttemptRefused, match="no attempt 2"):
        llm.invoke_structured(Answer, "sys", "user", hooks=rec.hooks())
    assert model.invocations == 1
    assert rec.events == [("before", 1), ("after", 1, 10, 1), ("before", 2)]


def test_refusal_before_the_first_attempt_sends_no_request() -> None:
    rec = Recorder(refuse_at=1)
    model = FakeChatModel([GOOD])
    llm = ChatStructuredLLM(model, backoff_s=0)  # type: ignore[arg-type]
    with pytest.raises(AttemptRefused):
        llm.invoke_structured(Answer, "sys", "user", hooks=rec.hooks())
    assert model.invocations == 0


def test_after_runs_for_a_failed_request_with_zero_usage() -> None:
    rec = Recorder()
    model = FakeChatModel([PermissionError("401")])
    llm = ChatStructuredLLM(model, backoff_s=0)  # type: ignore[arg-type]
    with pytest.raises(LLMCallError, match="PermissionError"):
        llm.invoke_structured(Answer, "sys", "user", hooks=rec.hooks())
    assert rec.events == [("before", 1), ("after", 1, 0, 0)]


def test_without_hooks_behaviour_is_unchanged() -> None:
    llm = ChatStructuredLLM(FakeChatModel([BAD, GOOD]), max_attempts=3, backoff_s=0)  # type: ignore[arg-type]
    parsed, usage = llm.invoke_structured(Answer, "sys", "user")
    assert parsed == Answer(text="ok")
    assert usage.input_tokens == 30


# --------------------------------------------------------------------------- tool calling


class FakeToolModel:
    """Stands in for a tool-bound chat model: returns canned messages, one per attempt."""

    def __init__(self, outputs: list[Any]) -> None:
        self.outputs = outputs
        self.invocations = 0

    def invoke(self, messages: Any) -> Any:
        self.invocations += 1
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


def _tool_llm(outputs: list[Any]) -> tuple[ChatToolCallingLLM, FakeToolModel]:
    model = FakeToolModel(outputs)
    return ChatToolCallingLLM(model, max_attempts=3, backoff_s=0), model  # type: ignore[arg-type]


def test_tool_calling_hooks_wrap_every_attempt() -> None:
    rec = Recorder()
    llm, _ = _tool_llm([openai.APIConnectionError(request=REQUEST), _raw(30, 3)])
    out = llm.invoke_messages([HumanMessage(content="hi")], hooks=rec.hooks())
    assert isinstance(out, AIMessage)
    assert rec.events == [
        ("before", 1),
        ("after", 1, 0, 0),
        ("before", 2),
        ("after", 2, 30, 3),
    ]


def test_tool_calling_refusal_before_a_retry_stops_unchanged() -> None:
    rec = Recorder(refuse_at=2)
    llm, model = _tool_llm([openai.APIConnectionError(request=REQUEST), _raw(30, 3)])
    with pytest.raises(AttemptRefused):
        llm.invoke_messages([HumanMessage(content="hi")], hooks=rec.hooks())
    assert model.invocations == 1


def test_tool_calling_without_hooks_is_unchanged() -> None:
    llm, _ = _tool_llm([_raw(1, 1)])
    assert isinstance(llm.invoke_messages([HumanMessage(content="hi")]), AIMessage)
