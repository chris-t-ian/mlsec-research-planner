"""Parse-failure retry policy (decision log D30): one retry with the parsing error as
feedback, never the model's raw output; HTTP-level retries unchanged. No network."""

from __future__ import annotations

from typing import Any

import httpx
import openai
import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel, Field, ValidationError

from mlsec_planner.agent.planner.llm_client import GuardedLLMCallError, failure_reason
from mlsec_planner.llm import (
    AttemptHooks,
    AttemptRefused,
    ChatStructuredLLM,
    ChatToolCallingLLM,
    LLMCallError,
)
from mlsec_planner.models import TokenUsage

RAW = "SECRET-RAW-MODEL-OUTPUT-42"


class Out(BaseModel):
    quote: str = Field(min_length=20)


def _validation_error() -> ValidationError:
    with pytest.raises(ValidationError) as info:
        Out.model_validate({"quote": RAW[:5]})
    return info.value


def _raw() -> AIMessage:
    return AIMessage(
        content=RAW,
        usage_metadata={"input_tokens": 10, "output_tokens": 1, "total_tokens": 11},
    )


def _bad(error: Exception | None = None) -> dict[str, Any]:
    return {"raw": _raw(), "parsed": None, "parsing_error": error or _validation_error()}


GOOD = {"raw": _raw(), "parsed": Out(quote="x" * 25), "parsing_error": None}


class FakeChat:
    def __init__(self, outputs: list[dict[str, Any] | Exception]) -> None:
        self.outputs = outputs
        self.requests: list[list[BaseMessage]] = []

    def with_structured_output(self, schema: Any, **kwargs: Any) -> RunnableLambda:
        def _invoke(messages: Any) -> dict[str, Any]:
            self.requests.append(list(messages))
            out = self.outputs.pop(0)
            if isinstance(out, Exception):
                raise out
            return out

        return RunnableLambda(_invoke)


def _llm(model: FakeChat) -> ChatStructuredLLM:
    return ChatStructuredLLM(model, max_attempts=3, backoff_s=0)  # type: ignore[arg-type]


def _text(messages: list[BaseMessage]) -> str:
    return "\n".join(str(m.content) for m in messages)


def test_identical_failure_makes_two_calls_the_second_with_feedback() -> None:
    model = FakeChat([_bad(), _bad(), _bad()])
    with pytest.raises(LLMCallError) as info:
        _llm(model).invoke_structured(Out, "sys", "user")
    assert len(model.requests) == 2
    first, second = model.requests
    assert len(first) == 2 and len(second) == 3
    feedback = second[-1]
    assert isinstance(feedback, HumanMessage)
    assert "quote" in feedback.content and "at least 20 characters" in feedback.content
    assert info.value.parsing_error is not None and info.value.parsing_error.startswith("quote:")
    assert RAW[:5] not in info.value.parsing_error


def test_success_on_retry() -> None:
    model = FakeChat([_bad(), GOOD])
    parsed, usage = _llm(model).invoke_structured(Out, "sys", "user")
    assert parsed == GOOD["parsed"]
    assert len(model.requests) == 2
    assert usage == TokenUsage(input_tokens=20, output_tokens=2, total_tokens=22)


def test_missing_tool_call_gets_feedback_too() -> None:
    model = FakeChat([{"raw": _raw(), "parsed": None, "parsing_error": None}, GOOD])
    _llm(model).invoke_structured(Out, "sys", "user")
    assert "no valid tool call" in str(model.requests[1][-1].content)


def test_http_errors_keep_three_attempts_without_feedback() -> None:
    err = openai.APIConnectionError(request=httpx.Request("POST", "https://x.invalid"))
    model = FakeChat([err, err, err])
    with pytest.raises(LLMCallError, match="APIConnectionError") as info:
        _llm(model).invoke_structured(Out, "sys", "user")
    assert len(model.requests) == 3
    assert all(len(r) == 2 for r in model.requests)
    assert info.value.parsing_error is None


def test_feedback_never_contains_raw_output() -> None:
    class Leaky(Exception):
        """Like an OutputParserException: its message embeds the completion."""

    for error in (_validation_error(), Leaky(f"Failed to parse {RAW}")):
        model = FakeChat([_bad(error), GOOD])
        _llm(model).invoke_structured(Out, "sys", "user")
        assert RAW not in _text(model.requests[1]) and RAW[:5] not in str(
            model.requests[1][-1].content
        )
    assert "Leaky" in str(model.requests[1][-1].content)


def test_budget_refusal_before_the_retry_sends_nothing() -> None:
    events: list[int] = []

    def before(attempt: int) -> None:
        events.append(attempt)
        if attempt == 2:
            raise AttemptRefused("budget")

    hooks = AttemptHooks(before=before, after=lambda *_: None)
    model = FakeChat([_bad(), GOOD])
    with pytest.raises(AttemptRefused):
        _llm(model).invoke_structured(Out, "sys", "user", hooks=hooks)
    assert events == [1, 2] and len(model.requests) == 1


def test_every_attempt_is_one_hook_pair() -> None:
    seen: list[tuple[str, int]] = []
    hooks = AttemptHooks(
        before=lambda a: seen.append(("before", a)),
        after=lambda a, u, s: seen.append(("after", a)),
    )
    with pytest.raises(LLMCallError):
        _llm(FakeChat([_bad(), _bad()])).invoke_structured(Out, "s", "u", hooks=hooks)
    assert seen == [("before", 1), ("after", 1), ("before", 2), ("after", 2)]


def test_failure_reason_shows_the_parsing_error_without_raw_text() -> None:
    try:
        try:
            _llm(FakeChat([_bad(), _bad()])).invoke_structured(Out, "s", "u")
        except LLMCallError as exc:
            raise GuardedLLMCallError(str(exc), [], exc.parsing_error) from exc
    except GuardedLLMCallError as guarded:
        cls, message = failure_reason(guarded)
        assert guarded.parsing_error
    assert cls == "_ParseFailure"
    assert "Out: quote:" in message and RAW[:5] not in message


class FakeToolModel:
    def __init__(self, outputs: list[Any]) -> None:
        self.outputs = outputs
        self.requests: list[list[BaseMessage]] = []

    def invoke(self, messages: Any) -> Any:
        self.requests.append(list(messages))
        return self.outputs.pop(0)


def test_tool_calling_parse_failure_retries_once_with_feedback() -> None:
    model = FakeToolModel(["not a message", "still not", AIMessage(content="ok")])
    llm = ChatToolCallingLLM(model, max_attempts=3, backoff_s=0)  # type: ignore[arg-type]
    with pytest.raises(LLMCallError, match="_ParseFailure") as info:
        llm.invoke_messages([HumanMessage(content="hi")])
    assert len(model.requests) == 2 and len(model.requests[1]) == 2
    assert info.value.parsing_error
    model = FakeToolModel(["not a message", AIMessage(content="ok")])
    llm = ChatToolCallingLLM(model, max_attempts=3, backoff_s=0)  # type: ignore[arg-type]
    assert llm.invoke_messages([HumanMessage(content="hi")]).content == "ok"


# ------------------------------------------------------------------ history (retry turns)


def test_history_follows_system_and_user_and_feedback_follows_history() -> None:
    history = [AIMessage(content="earlier answer"), HumanMessage(content="please fix")]
    model = FakeChat([_bad(), GOOD])
    _llm(model).invoke_structured(Out, "sys", "user", history=history)
    first, second = model.requests
    assert [type(m).__name__ for m in first] == [
        "SystemMessage",
        "HumanMessage",
        "AIMessage",
        "HumanMessage",
    ]
    assert [m.content for m in first] == ["sys", "user", "earlier answer", "please fix"]
    assert [m.content for m in second[:4]] == [m.content for m in first]
    assert len(second) == 5 and "rejected" in str(second[-1].content)  # feedback appended


def test_default_history_leaves_the_messages_unchanged() -> None:
    plain, explicit = FakeChat([GOOD]), FakeChat([GOOD])
    _llm(plain).invoke_structured(Out, "sys", "user")
    _llm(explicit).invoke_structured(Out, "sys", "user", history=())
    assert [(type(m), m.content) for m in plain.requests[0]] == [
        (type(m), m.content) for m in explicit.requests[0]
    ]
    assert len(plain.requests[0]) == 2
