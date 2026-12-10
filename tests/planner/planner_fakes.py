"""Offline fakes for planner tests: a scripted chat model behind the real llm.py wrappers.

`ScriptedChat` replays a list of AIMessages / exceptions, one per request, so the real retry
loops of ChatStructuredLLM / ChatToolCallingLLM (and their AttemptHooks) run unchanged.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import BaseModel, Field, PrivateAttr

from mlsec_planner.agent.planner.llm_client import LLMClientDeps, ToolLLMClientDeps
from mlsec_planner.agent.planner.prompt_files import PromptFiles
from mlsec_planner.config import ModelPrice
from mlsec_planner.llm import ChatStructuredLLM, ChatToolCallingLLM

PRICE = ModelPrice(usd_per_1m_in=1.0, usd_per_1m_out=4.0)
MODEL = "test/model-20260101"
Step = AIMessage | Exception

# Fixture prompts: tests never depend on the shipped prompts/ that Chris edits.
PROMPTS = PromptFiles(Path(__file__).resolve().parent / "fixtures" / "prompts")


def usage(tokens_in: int, tokens_out: int) -> dict[str, int]:
    return {
        "input_tokens": tokens_in,
        "output_tokens": tokens_out,
        "total_tokens": tokens_in + tokens_out,
    }


def structured_reply(obj: BaseModel, tokens_in: int = 100, tokens_out: int = 50) -> AIMessage:
    """What a provider returns for a function-calling structured-output request."""
    return AIMessage(
        content="",
        tool_calls=[{"name": type(obj).__name__, "args": obj.model_dump(mode="json"), "id": "c1"}],
        usage_metadata=usage(tokens_in, tokens_out),  # type: ignore[arg-type]
    )


def unparseable_reply(tokens_in: int = 100, tokens_out: int = 50) -> AIMessage:
    """An answer without a tool call: the wrapper treats it as a parse failure and retries."""
    return AIMessage(content="sorry", usage_metadata=usage(tokens_in, tokens_out))  # type: ignore[arg-type]


class ScriptedChat(BaseChatModel):
    """Returns the scripted steps in order; raises if a step is an exception."""

    steps: list[Any]
    _calls: list[list[BaseMessage]] = PrivateAttr(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    @property
    def requests(self) -> list[list[BaseMessage]]:
        return self._calls

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> ScriptedChat:  # type: ignore[override]
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self._calls.append(list(messages))
        if not self.steps:
            raise AssertionError("ScriptedChat ran out of scripted steps")
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return ChatResult(generations=[ChatGeneration(message=step)])


def _counter(text: str) -> int:
    """Deterministic, offline stand-in for token_estimator: 1 token per 4 characters."""
    return max(1, len(text) // 4)


def llm_deps(
    steps: Sequence[Step],
    *,
    max_tokens: int = 1000,
    count_tokens: Callable[[str], int] = _counter,
) -> tuple[LLMClientDeps, ScriptedChat]:
    chat = ScriptedChat(steps=list(steps))
    deps = LLMClientDeps(
        llm=ChatStructuredLLM(chat, max_attempts=3, backoff_s=0),
        model=MODEL,
        price=PRICE,
        max_tokens=max_tokens,
        count_tokens=count_tokens,
    )
    return deps, chat


def tool_llm_deps(
    steps: Sequence[Step],
    *,
    max_tokens: int = 1000,
    count_tokens: Callable[[str], int] = _counter,
    tool_schemas_json: str = "[]",
) -> tuple[ToolLLMClientDeps, ScriptedChat]:
    chat = ScriptedChat(steps=list(steps))
    deps = ToolLLMClientDeps(
        llm=ChatToolCallingLLM(chat, max_attempts=3, backoff_s=0),
        model=MODEL,
        price=PRICE,
        max_tokens=max_tokens,
        count_tokens=count_tokens,
        tool_schemas_json=tool_schemas_json,
    )
    return deps, chat


class RespondingChat(ScriptedChat):
    """Answers with respond(messages): deterministic under parallel workers, which share one
    model and would interleave a scripted list in any order."""

    steps: list[Any] = Field(default_factory=list)
    respond: Callable[[list[BaseMessage]], AIMessage]

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self._calls.append(list(messages))
        return ChatResult(generations=[ChatGeneration(message=self.respond(list(messages)))])


def responding_tool_llm_deps(
    respond: Callable[[list[BaseMessage]], AIMessage],
    *,
    tool_schemas_json: str = "[]",
) -> tuple[ToolLLMClientDeps, RespondingChat]:
    chat = RespondingChat(respond=respond)
    deps = ToolLLMClientDeps(
        llm=ChatToolCallingLLM(chat, max_attempts=3, backoff_s=0),
        model=MODEL,
        price=PRICE,
        max_tokens=1000,
        count_tokens=_counter,
        tool_schemas_json=tool_schemas_json,
    )
    return deps, chat


def tool_call(name: str, args: dict[str, Any], call_id: str, tokens: int = 10) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id}],
        usage_metadata=usage(tokens, tokens),  # type: ignore[arg-type]
    )


def final_answer(tokens: int = 10) -> AIMessage:
    return AIMessage(content="done", usage_metadata=usage(tokens, tokens))  # type: ignore[arg-type]


class FakeSource:
    """SourceClient (Stream B protocol) answering with respond(req); records requests."""

    def __init__(self, name: Any, respond: Callable[[Any], Any]) -> None:
        self.name = name
        self._respond = respond
        self.requests: list[Any] = []

    def search(self, req: Any) -> Any:
        self.requests.append(req)
        return self._respond(req)


def overclaim_reply(
    *items: tuple[str, str, str], tokens_in: int = 100, tokens_out: int = 50
) -> AIMessage:
    """An OverclaimOut reply with (claim, problem, suggested_rewrite) items."""
    from mlsec_planner.contracts import OverclaimItemOut, OverclaimOut

    out = OverclaimOut(
        items=[OverclaimItemOut(claim=c, problem=p, suggested_rewrite=r) for c, p, r in items]
    )
    return structured_reply(out, tokens_in, tokens_out)


def critic_llm_deps(steps: Sequence[Step] | None = None) -> tuple[LLMClientDeps, ScriptedChat]:
    """The critic's O3 client. Default: ten empty answers (no findings), more than any test
    run reaches."""
    return llm_deps(list(steps) if steps is not None else [overclaim_reply() for _ in range(10)])
