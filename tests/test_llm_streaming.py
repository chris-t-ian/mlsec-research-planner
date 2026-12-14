"""Streaming LLM wrapper (``mlsec_planner.llm.ChatStreamingLLM``)."""

from __future__ import annotations

from collections.abc import Iterator

import openai
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage

from mlsec_planner.llm import ChatStreamingLLM, LLMCallError

# --------------------------------------------------------------------------- streaming LLM


class _ScriptedModel:
    """Duck-typed chat model whose ``stream`` follows a script per attempt."""

    def __init__(self, attempts: list[list[str | Exception]]) -> None:
        self.attempts = attempts
        self.calls = 0

    def stream(self, _messages: list[BaseMessage]) -> Iterator[AIMessageChunk]:
        script = self.attempts[self.calls]
        self.calls += 1
        for item in script:
            if isinstance(item, Exception):
                raise item
            yield AIMessageChunk(content=item, response_metadata={"model_name": "prov/model"})


def _conn_error() -> openai.APIConnectionError:
    import httpx

    return openai.APIConnectionError(request=httpx.Request("POST", "https://example.invalid"))


def test_chat_streaming_llm_streams_tokens() -> None:
    model = GenericFakeChatModel(messages=iter([AIMessage(content="LiRA is better [1].")]))
    tokens: list[str] = []
    res = ChatStreamingLLM(model, model_name="m").stream_text("sys", "user", tokens.append)
    assert len(tokens) > 1
    assert "".join(tokens) == res.text == "LiRA is better [1]."
    assert res.model == "m"


def test_chat_streaming_llm_retries_before_first_token() -> None:
    model = _ScriptedModel([[_conn_error()], ["ok ", "[1]"]])
    tokens: list[str] = []
    llm = ChatStreamingLLM(model, max_attempts=3, backoff_s=0)  # type: ignore[arg-type]
    res = llm.stream_text("s", "u", tokens.append)
    assert res.text == "ok [1]"
    assert res.model == "prov/model"  # not concatenated across chunks
    assert model.calls == 2 and tokens == ["ok ", "[1]"]


def test_chat_streaming_llm_does_not_retry_after_tokens() -> None:
    model = _ScriptedModel([["partial ", _conn_error()], ["never"]])
    llm = ChatStreamingLLM(model, max_attempts=3, backoff_s=0)  # type: ignore[arg-type]
    with pytest.raises(LLMCallError, match="interrupted"):
        llm.stream_text("s", "u", lambda _: None)
    assert model.calls == 1
