"""Chat model factory for OpenRouter (OpenAI-compatible API)."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol, TypeVar

import openai
from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field, SecretStr, ValidationError
from tenacity import (
    RetryError,
    Retrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from mlsec_planner.config import Settings, get_settings
from mlsec_planner.contracts import CONTRACTS_VERSION
from mlsec_planner.llm_replay import (
    STORE_FILE,
    ReplayMode,
    ReplayStore,
    RunReplayStore,
    StagedReplayStore,
    free_copy,
    request_key,
)
from mlsec_planner.models import TokenUsage

logger = logging.getLogger(__name__)

Role = Literal["main", "judge", "critic"]


class LLMConfigError(RuntimeError):
    """Raised when the LLM cannot be configured (e.g. missing API key)."""


class LLMCallError(RuntimeError):
    """An LLM call failed after retries. The message never contains secrets or prompts.

    `parsing_error` (set when the last failure was a parse failure) is the failing field(s)
    and validation message, truncated, never raw model output.
    """

    def __init__(self, message: str = "", parsing_error: str | None = None) -> None:
        super().__init__(message)
        self.parsing_error = parsing_error


REPLAY_MISS_MESSAGE = "This step was not recorded for demo mode."


class ReplayMissError(LLMCallError):
    """Replay mode found no recorded response for this request. Never retried, never sent."""

    def __init__(
        self, message: str = REPLAY_MISS_MESSAGE, parsing_error: str | None = None
    ) -> None:
        super().__init__(message, parsing_error)


def _parsing_error_of(exc: BaseException | None) -> str | None:
    return exc.detail if isinstance(exc, _ParseFailure) else None


class AttemptRefused(Exception):
    """Raised by `AttemptHooks.before` to stop before an attempt is sent.

    Never retried and never wrapped in LLMCallError: it reaches the caller unchanged.
    """


@dataclass(frozen=True)
class AttemptHooks:
    """Callbacks around every single attempt inside a wrapper's retry loop.

    `before(attempt)` runs before each request (attempt counts from 1) and may raise
    AttemptRefused to stop. `after(attempt, usage, latency_s)` runs after each request,
    successful or not, with the tokens reported for that attempt alone (zeros if none).
    """

    before: Callable[[int], None]
    after: Callable[[int, TokenUsage, float], None]


# Request-level ``cache_control`` turns on Anthropic's automatic prompt caching: the
# breakpoint moves to the last cacheable block, so each agent step reads everything the
# previous step already sent (system prompt, question, earlier tool results) from the cache.
# Per-block breakpoints would not work here: LangChain drops ``cache_control`` from tool
# messages, and the system prompt alone is below Anthropic's minimum cacheable length.
# Only the tool-calling agent loop resends its prefix; single-shot calls (answer generation,
# structured judge calls) would pay the 1.25x cache-write price without ever reading it back,
# so they are built without caching.
PROMPT_CACHE_PREFIXES = ("anthropic/",)
_AUTO_CACHE = {"cache_control": {"type": "ephemeral"}}


def uses_prompt_cache(model: str, settings: Settings) -> bool:
    return settings.llm.prompt_cache and model.startswith(PROMPT_CACHE_PREFIXES)


class ReplayChatOpenAI(ChatOpenAI):
    """ChatOpenAI with a record/replay store under the model call (demo mode).

    Sits below bind_tools / with_structured_output, so tools, schema and tool_choice arrive in
    `kwargs` and are part of the key. `record`: real call, then store the raw response.
    `replay`: never calls the provider; a miss raises ReplayMissError.
    """

    replay_mode: ReplayMode = "off"
    replay_store: ReplayStore | StagedReplayStore | RunReplayStore | None = Field(
        default=None, exclude=True
    )
    replay_role: str | None = None
    replay_contracts_version: str = CONTRACTS_VERSION

    def _key(
        self, messages: list[BaseMessage], stop: list[str] | None, kwargs: dict[str, Any]
    ) -> str:
        params = {
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "extra_body": self.extra_body,
            "stop": stop,
            "call": kwargs,
        }
        return request_key(self.model_name, messages, params, self.replay_contracts_version)

    def _lookup(self, key: str) -> ChatResult:
        hit = self.replay_store.get(key) if self.replay_store is not None else None
        if hit is None:
            raise ReplayMissError()
        return ChatResult(generations=[ChatGeneration(message=free_copy(hit))])

    def _record(self, key: str, result: ChatResult) -> None:
        message = result.generations[0].message if result.generations else None
        if self.replay_store is not None and isinstance(message, AIMessage):
            try:
                self.replay_store.put(key, self.model_name, self.replay_role, message)
            except Exception:
                # The answer was paid for and is still returned; the demo would miss this step.
                logger.error(
                    "Recording this LLM response FAILED (role=%s): demo mode will miss it.",
                    self.replay_role,
                    exc_info=True,
                )

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        if self.replay_mode == "off":
            return super()._generate(messages, stop, run_manager, **kwargs)
        key = self._key(messages, stop, kwargs)
        if self.replay_mode == "replay":
            return self._lookup(key)
        result = super()._generate(messages, stop, run_manager, **kwargs)
        self._record(key, result)
        return result

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        if self.replay_mode == "off":
            return await super()._agenerate(messages, stop, run_manager, **kwargs)
        key = self._key(messages, stop, kwargs)
        if self.replay_mode == "replay":
            return self._lookup(key)
        result = await super()._agenerate(messages, stop, run_manager, **kwargs)
        self._record(key, result)
        return result

    def _stream(self, *args: Any, **kwargs: Any) -> Any:
        if self.replay_mode == "replay":  # streamed answers are not recorded
            raise ReplayMissError()
        return super()._stream(*args, **kwargs)


def open_recording_store(settings: Settings) -> StagedReplayStore | None:
    """A fresh per-run staging buffer in front of the shared store, or None unless
    llm.replay_mode is "record". Pass it as `store` to the model factories of ONE run, then
    call llm_replay.commit_staged at the run's end."""
    if settings.llm.replay_mode != "record":
        return None
    return StagedReplayStore(ReplayStore(settings.paths.resolve().cache_dir / STORE_FILE))


def open_run_store(settings: Settings) -> RunReplayStore | None:
    """The store of ONE run in either mode (None when replay_mode is "off"): in record mode
    the staging buffer, in replay mode the shared store, each wrapped in a RunReplayStore that
    counts identical requests per run (llm_replay.occurrence_key). Pass it as `store` to the
    factories of ONE run; call llm_replay.commit_staged at the end of a recording run (a
    no-op in replay mode)."""
    staged = open_recording_store(settings)
    if staged is not None:
        return RunReplayStore(staged)
    if settings.llm.replay_mode == "replay":
        return RunReplayStore(ReplayStore(settings.paths.resolve().cache_dir / STORE_FILE))
    return None


def _build(
    model: str,
    settings: Settings,
    *,
    cache: bool = False,
    role: str | None = None,
    store: ReplayStore | StagedReplayStore | RunReplayStore | None = None,
) -> ChatOpenAI:
    mode = settings.llm.replay_mode
    key = settings.openrouter_api_key
    api_key: SecretStr
    if mode == "replay":
        # Offline: no request is ever made, so no key is needed (and none is used).
        api_key = SecretStr("not-used-in-replay")
    elif key is None or not key.get_secret_value():
        raise LLMConfigError("OPENROUTER_API_KEY is not set. Add it to your .env file.")
    else:
        api_key = key
    kwargs: dict[str, Any] = {
        "model": model,
        "base_url": settings.llm.base_url,
        "api_key": api_key,
        "timeout": settings.llm.timeout_s,
        "max_retries": settings.llm.max_retries,
        "temperature": settings.llm.temperature,
        "max_tokens": settings.llm.max_tokens,
        "extra_body": dict(_AUTO_CACHE) if cache and uses_prompt_cache(model, settings) else None,
        "stream_usage": True,
    }
    if mode == "off":
        return ChatOpenAI(**kwargs)
    if store is None:
        store = ReplayStore(settings.paths.resolve().cache_dir / STORE_FILE)
    # disable_streaming: stream()/astream()/streaming callbacks fall back to one _generate /
    # _agenerate call, so every path goes through the store and none reaches the provider.
    return ReplayChatOpenAI(
        disable_streaming=True, **kwargs, replay_mode=mode, replay_store=store, replay_role=role
    )


def get_chat_model(
    role: Role,
    settings: Settings | None = None,
    model: str | None = None,
    store: ReplayStore | StagedReplayStore | RunReplayStore | None = None,
) -> Runnable[LanguageModelInput, BaseMessage]:
    """Return the chat model for `role` (or `model`), falling back to the fallback model."""
    settings = settings or get_settings()
    model_name = model or getattr(settings.models, role)
    primary = _build(model_name, settings, role=role, store=store)
    fallback_name = settings.models.fallback
    if fallback_name is None or fallback_name == model_name:
        return primary
    logger.debug("LLM role=%s model=%s fallback=%s", role, model_name, fallback_name)
    return primary.with_fallbacks([_build(fallback_name, settings, role=role, store=store)])


# --------------------------------------------------------------------------- structured output

T = TypeVar("T", bound=BaseModel)


class StructuredLLM(Protocol):
    """Returns a Pydantic object for a (system, user) prompt, plus the tokens it used."""

    def invoke_structured(
        self, schema: type[T], system: str, user: str, *, history: Sequence[BaseMessage] = ()
    ) -> tuple[T, TokenUsage]:
        """Raise :class:`LLMCallError` on failure. `history`: turns sent after (system, user)."""
        ...


PARSE_DETAIL_MAX_CHARS = 300
_PARSE_FIELD_MAX = 3


class _ParseFailure(Exception):
    """The model answered, but not with a valid instance of the schema.

    str() is "<schema>: <detail>"; detail names the failing field(s) and the validation
    message, truncated, and never the model's raw output (decision log D30).
    """

    def __init__(self, schema_name: str, detail: str = "") -> None:
        self.schema_name = schema_name
        self.detail = detail
        super().__init__(f"{schema_name}: {detail}" if detail else schema_name)


def parse_detail(parsing_error: object) -> str:
    """Failing field(s) and validation message of a parsing error, without any model text.

    A pydantic ValidationError contributes loc + msg only (never `input` or the raw JSON);
    any other exception only its class name, because parser errors embed the completion.
    """
    if parsing_error is None:
        return "no valid tool call in the answer"
    if isinstance(parsing_error, ValidationError):
        parts = []
        for err in parsing_error.errors(include_input=False, include_url=False)[:_PARSE_FIELD_MAX]:
            field = ".".join(str(x) for x in err.get("loc", ())) or "output"
            parts.append(f"{field}: {' '.join(str(err.get('msg', '')).split())[:120]}")
        text = "; ".join(parts)
    else:
        text = f"unparseable answer ({type(parsing_error).__name__})"
    return text[:PARSE_DETAIL_MAX_CHARS]


def _feedback(failure: _ParseFailure) -> HumanMessage:
    return HumanMessage(
        content=(
            f"Your previous answer was rejected: {failure.detail or 'invalid format'}. "
            f"Answer again and fix exactly these problems (schema {failure.schema_name})."
        )
    )


class _ParseRetryPolicy:
    """Parse failures: exactly one retry (with feedback); HTTP-level errors: up to the limit."""

    def __init__(self) -> None:
        self.parse_failures = 0

    def __call__(self, state: Any) -> bool:
        exc = state.outcome.exception() if state.outcome else None
        if isinstance(exc, _ParseFailure):
            self.parse_failures += 1
            return self.parse_failures == 1
        return isinstance(exc, _TRANSIENT)


# Transient HTTP-level errors worth retrying ourselves (on top of the client's own retries).
_TRANSIENT = (
    openai.APIConnectionError,
    openai.APITimeoutError,
    openai.RateLimitError,
    openai.InternalServerError,
)


def usage_from_message(message: Any) -> TokenUsage:
    """Token usage reported on an AIMessage (zeros if the provider sent none)."""
    meta = getattr(message, "usage_metadata", None) or {}
    details = meta.get("input_token_details") or {}
    return TokenUsage(
        input_tokens=int(meta.get("input_tokens") or 0),
        output_tokens=int(meta.get("output_tokens") or 0),
        total_tokens=int(meta.get("total_tokens") or 0),
        cache_read_tokens=int(details.get("cache_read") or 0),
        cache_write_tokens=int(details.get("cache_creation") or 0),
    )


class ChatStructuredLLM:
    """:class:`StructuredLLM` on a LangChain chat model (tool calling, retried with tenacity).

    Timeouts come from the chat model (``llm.timeout_s``). Failed attempts are retried with
    exponential backoff; the final failure is raised as :class:`LLMCallError`.
    """

    def __init__(
        self,
        model: Runnable[LanguageModelInput, BaseMessage],
        max_attempts: int = 3,
        backoff_s: float = 1.0,
    ) -> None:
        self._model = model
        self._max_attempts = max(1, max_attempts)
        self._backoff_s = backoff_s

    def invoke_structured(
        self,
        schema: type[T],
        system: str,
        user: str,
        *,
        hooks: AttemptHooks | None = None,
        history: Sequence[BaseMessage] = (),
    ) -> tuple[T, TokenUsage]:
        """`hooks` (optional) wraps every attempt; see AttemptHooks. `history` (optional) is
        sent after (system, user), before any parse-retry feedback."""
        runnable = self._model.with_structured_output(  # type: ignore[attr-defined]
            schema, method="function_calling", include_raw=True
        )
        base: list[BaseMessage] = [
            SystemMessage(content=system),
            HumanMessage(content=user),
            *history,
        ]
        feedback: list[BaseMessage] = []
        usage = TokenUsage()
        attempt = 0

        def _once() -> T:
            nonlocal usage, attempt
            attempt += 1
            if hooks is not None:
                hooks.before(attempt)
            attempt_usage = TokenUsage()
            start = time.monotonic()
            try:
                out = runnable.invoke([*base, *feedback])
                attempt_usage = usage_from_message(out.get("raw"))
                usage = usage + attempt_usage
            finally:
                if hooks is not None:
                    hooks.after(attempt, attempt_usage, time.monotonic() - start)
            parsed = out.get("parsed")
            if out.get("parsing_error") is not None or not isinstance(parsed, schema):
                failure = _ParseFailure(schema.__name__, parse_detail(out.get("parsing_error")))
                feedback[:] = [_feedback(failure)]
                raise failure
            return parsed

        retrying = Retrying(
            stop=stop_after_attempt(self._max_attempts),
            wait=wait_exponential(multiplier=self._backoff_s, max=20),
            retry=_ParseRetryPolicy(),
            reraise=False,
        )
        try:
            result = retrying(_once)
        except (AttemptRefused, ReplayMissError):
            raise
        except RetryError as exc:
            cause = exc.last_attempt.exception()
            name = type(cause).__name__ if cause else "unknown"
            raise LLMCallError(
                f"LLM call for {schema.__name__} failed ({name})", _parsing_error_of(cause)
            ) from cause
        except _ParseFailure as exc:  # the single feedback retry also failed
            raise LLMCallError(
                f"LLM call for {schema.__name__} failed (_ParseFailure)", exc.detail
            ) from exc
        except Exception as exc:  # non-retryable (auth, bad request, ...)
            raise LLMCallError(
                f"LLM call for {schema.__name__} failed ({type(exc).__name__})"
            ) from exc
        return result, usage


def get_structured_llm(
    role: Role,
    settings: Settings | None = None,
    store: ReplayStore | StagedReplayStore | RunReplayStore | None = None,
) -> ChatStructuredLLM:
    settings = settings or get_settings()
    return ChatStructuredLLM(
        get_chat_model(role, settings, store=store), max_attempts=settings.llm.max_retries
    )


# --------------------------------------------------------------------------- tool calling


class ToolCallingLLM(Protocol):
    """Chat model bound to tools: returns an AIMessage (text and/or tool calls)."""

    def invoke_messages(self, messages: Sequence[BaseMessage]) -> AIMessage:
        """Raise :class:`LLMCallError` on failure."""
        ...


class ChatToolCallingLLM:
    """:class:`ToolCallingLLM` on a tool-bound LangChain chat model (tenacity retries)."""

    def __init__(
        self,
        model: Runnable[LanguageModelInput, BaseMessage],
        max_attempts: int = 3,
        backoff_s: float = 1.0,
        model_name: str | None = None,
    ) -> None:
        self._model = model
        self._max_attempts = max(1, max_attempts)
        self._backoff_s = backoff_s
        self.model_name = model_name

    def invoke_messages(
        self, messages: Sequence[BaseMessage], *, hooks: AttemptHooks | None = None
    ) -> AIMessage:
        """`hooks` (optional) wraps every attempt; see AttemptHooks."""
        attempt = 0
        feedback: list[BaseMessage] = []

        def _once() -> AIMessage:
            nonlocal attempt
            attempt += 1
            if hooks is not None:
                hooks.before(attempt)
            attempt_usage = TokenUsage()
            start = time.monotonic()
            try:
                out = self._model.invoke([*messages, *feedback])
                attempt_usage = usage_from_message(out)
            finally:
                if hooks is not None:
                    hooks.after(attempt, attempt_usage, time.monotonic() - start)
            if not isinstance(out, AIMessage):
                failure = _ParseFailure("AIMessage", "the answer was not an assistant message")
                feedback[:] = [_feedback(failure)]
                raise failure
            return out

        retrying = Retrying(
            stop=stop_after_attempt(self._max_attempts),
            wait=wait_exponential(multiplier=self._backoff_s, max=20),
            retry=_ParseRetryPolicy(),
            reraise=False,
        )
        try:
            return retrying(_once)
        except (AttemptRefused, ReplayMissError):
            raise
        except RetryError as exc:
            cause = exc.last_attempt.exception()
            name = type(cause).__name__ if cause else "unknown"
            raise LLMCallError(
                f"Tool-calling LLM call failed ({name})", _parsing_error_of(cause)
            ) from cause
        except _ParseFailure as exc:
            raise LLMCallError("Tool-calling LLM call failed (_ParseFailure)", exc.detail) from exc
        except Exception as exc:  # non-retryable (auth, bad request, ...)
            raise LLMCallError(f"Tool-calling LLM call failed ({type(exc).__name__})") from exc


def get_tool_calling_llm(
    role: Role,
    tools: Sequence[Any],
    settings: Settings | None = None,
    model: str | None = None,
    store: ReplayStore | StagedReplayStore | RunReplayStore | None = None,
) -> ChatToolCallingLLM:
    """The ``role`` model, or ``model`` if given (with fallback model), bound to ``tools``."""
    settings = settings or get_settings()
    model_name = model or getattr(settings.models, role)
    primary: Runnable[LanguageModelInput, BaseMessage] = _build(
        model_name, settings, cache=True, role=role, store=store
    ).bind_tools(list(tools))
    fallback_name = settings.models.fallback
    if fallback_name is not None and fallback_name != model_name:
        primary = primary.with_fallbacks(
            [
                _build(fallback_name, settings, cache=True, role=role, store=store).bind_tools(
                    list(tools)
                )
            ]
        )
    return ChatToolCallingLLM(primary, max_attempts=settings.llm.max_retries, model_name=model_name)


# --------------------------------------------------------------------------- streaming


class StreamResult(BaseModel):
    text: str
    usage: TokenUsage = TokenUsage()
    model: str | None = None


class StreamingLLM(Protocol):
    """Streams a text answer for a (system, user) prompt, calling ``on_token`` per chunk."""

    def stream_text(self, system: str, user: str, on_token: Callable[[str], None]) -> StreamResult:
        """Raise :class:`LLMCallError` on failure."""
        ...


class _EmptyResponse(Exception):
    """The model returned no text."""


class _StreamInterrupted(Exception):
    """The stream failed after tokens were already emitted (not retried)."""


def content_text(content: Any) -> str:
    """Text of a message (chunk) content: a string or a list of content blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "".join(parts)
    return ""


class ChatStreamingLLM:
    """:class:`StreamingLLM` on a LangChain chat model.

    A call is retried (exponential backoff) only while no token has been emitted yet;
    once tokens reached ``on_token``, a failure is final, so the UI never sees text twice.
    """

    def __init__(
        self,
        model: Runnable[LanguageModelInput, BaseMessage],
        max_attempts: int = 3,
        backoff_s: float = 1.0,
        model_name: str | None = None,
    ) -> None:
        self._model = model
        self._max_attempts = max(1, max_attempts)
        self._backoff_s = backoff_s
        self._model_name = model_name

    def stream_text(self, system: str, user: str, on_token: Callable[[str], None]) -> StreamResult:
        messages = [SystemMessage(content=system), HumanMessage(content=user)]
        emitted = False

        def _once() -> StreamResult:
            nonlocal emitted
            parts: list[str] = []
            agg: Any = None
            model: str | None = None
            try:
                for chunk in self._model.stream(messages):
                    agg = chunk if agg is None else agg + chunk
                    # Read per chunk: adding chunks concatenates metadata strings.
                    meta = getattr(chunk, "response_metadata", None) or {}
                    model = model or meta.get("model_name") or meta.get("model")
                    text = content_text(getattr(chunk, "content", ""))
                    if text:
                        emitted = True
                        parts.append(text)
                        on_token(text)
            except Exception as exc:
                if emitted:
                    raise _StreamInterrupted(type(exc).__name__) from exc
                raise
            text = "".join(parts)
            if not text.strip():
                raise _EmptyResponse()
            return StreamResult(
                text=text, usage=usage_from_message(agg), model=model or self._model_name
            )

        retrying = Retrying(
            stop=stop_after_attempt(self._max_attempts),
            wait=wait_exponential(multiplier=self._backoff_s, max=20),
            retry=retry_if_exception(
                lambda e: not emitted and isinstance(e, (*_TRANSIENT, _EmptyResponse))
            ),
            reraise=False,
        )
        try:
            return retrying(_once)
        except ReplayMissError:
            raise
        except RetryError as exc:
            cause = exc.last_attempt.exception()
            name = type(cause).__name__ if cause else "unknown"
            raise LLMCallError(f"Streaming LLM call failed ({name})") from cause
        except _StreamInterrupted as exc:
            raise LLMCallError(f"LLM stream interrupted ({exc})") from exc
        except Exception as exc:  # non-retryable (auth, bad request, ...)
            raise LLMCallError(f"Streaming LLM call failed ({type(exc).__name__})") from exc


def get_streaming_llm(
    role: Role,
    settings: Settings | None = None,
    model: str | None = None,
    store: ReplayStore | StagedReplayStore | RunReplayStore | None = None,
) -> ChatStreamingLLM:
    settings = settings or get_settings()
    return ChatStreamingLLM(
        get_chat_model(role, settings, model, store=store),
        max_attempts=settings.llm.max_retries,
        model_name=model or getattr(settings.models, role),
    )
