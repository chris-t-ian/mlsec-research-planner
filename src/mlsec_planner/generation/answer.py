"""Cited answer generation: retrieve, build a spotlighted prompt, stream, parse citations.

Pipeline of :func:`answer` (events on the sink, step ids ``generation:<strategy>:<stage>``):

    retrieval stages   see mlsec_planner.retrieval.strategies
    generate           streams raw model tokens (with ``[n]`` markers) to ``sink.token``
    cite               validates markers, builds Citation objects, renders author-year text

The model cites sources as ``[n]`` markers. After streaming, markers that point to no
source are removed and logged as citation errors; valid markers are rendered as
``(Shokri et al. 2017 [1])`` in :attr:`Answer.text`, keeping the number for the UI.
:attr:`Answer.raw_text` keeps the validated numeric markers only.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Sequence
from functools import lru_cache
from typing import Any

from mlsec_planner.config import GenerationConfig, Settings, get_settings
from mlsec_planner.events import EventSink, NullSink
from mlsec_planner.generation.prompts import build_messages, new_boundary
from mlsec_planner.llm import (
    LLMCallError,
    LLMConfigError,
    StreamingLLM,
    get_streaming_llm,
)
from mlsec_planner.models import (
    Answer,
    Chunk,
    Citation,
    RetrievalTrace,
    ScoredChunk,
    TokenUsage,
    ToolCitation,
    ToolEvidence,
)
from mlsec_planner.retrieval.strategies import (
    RetrievalDeps,
    StrategyConfig,
    default_deps,
    retrieve,
)
from mlsec_planner.verification.citations import (
    _NUM,
    _RUN,
    _TOOL_NUM,
    _TOOL_RUN,
    GenerationError,
    ParsedCitations,
    author_year_label,
    make_excerpt,
    make_sources,
    parse_citations,
    surname,
)

logger = logging.getLogger(__name__)

NO_SOURCES_MESSAGE = (
    "I could not find any passages in the indexed papers that match this question, so I "
    "cannot answer it with citations. You can use the arXiv search tool to find and add "
    "relevant papers."
)
LLM_FAILED_MESSAGE = (
    "The language model could not produce an answer right now. Please try again in a moment."
)


def citation_ref_name(citation: Citation) -> str:
    """Display name of a citation, e.g. ``[1] Shokri et al. 2017`` (UIs key elements by it)."""
    return f"[{citation.number}] {citation.label}"


def render_with_references(
    raw_text: str,
    citations: Sequence[Citation],
    tool_citations: Sequence[ToolCitation] = (),
    strip: bool = True,
) -> str:
    """Render :attr:`Answer.raw_text` with each marker run as ``([1] Shokri et al. 2017; ...)``.

    Uses :func:`citation_ref_name`, so a UI can attach one element per citation under that
    name. Tool markers become ``(dp_accountant [T1])``. Markers without a citation are
    dropped (raw_text only holds validated markers, so this is defensive). ``strip=False``
    keeps surrounding whitespace (for rendering an answer piece by piece).
    """
    by_number = {c.number: c for c in citations}
    tools = {t.number: t for t in tool_citations}

    def _sources(m: re.Match[str]) -> str:
        seen: list[int] = []
        for n in (int(x) for x in _NUM.findall(m["run"])):
            if n in by_number and n not in seen:
                seen.append(n)
        if not seen:
            return ""
        pre = m["pre"]
        if not pre and m.start() > 0 and not m.string[m.start() - 1].isspace():
            pre = " "
        return pre + "(" + "; ".join(citation_ref_name(by_number[n]) for n in seen) + ")"

    def _tools(m: re.Match[str]) -> str:
        seen = [n for n in dict.fromkeys(int(x) for x in _TOOL_NUM.findall(m["run"])) if n in tools]
        if not seen:
            return ""
        pre = m["pre"]
        if not pre and m.start() > 0 and not m.string[m.start() - 1].isspace():
            pre = " "
        return pre + "(" + "; ".join(f"{tools[n].name} [T{n}]" for n in seen) + ")"

    out = _TOOL_RUN.sub(_tools, _RUN.sub(_sources, raw_text))
    return out.strip() if strip else out


# --------------------------------------------------------------------------- dependencies


class AnswerDeps:
    """Retrieval dependencies, the streaming LLM and generation settings."""

    def __init__(
        self,
        retrieval: RetrievalDeps,
        llm: StreamingLLM,
        config: GenerationConfig | None = None,
        model_name: str | None = None,
    ) -> None:
        self.retrieval = retrieval
        self.llm = llm
        self.config = config or GenerationConfig()
        self.model_name = model_name

    @classmethod
    def from_settings(
        cls, settings: Settings | None = None, retrieval: RetrievalDeps | None = None
    ) -> AnswerDeps:
        settings = settings or get_settings()
        try:
            llm = get_streaming_llm("main", settings)
        except LLMConfigError as exc:
            raise GenerationError(
                "No language model is configured. Set OPENROUTER_API_KEY in your .env file."
            ) from exc
        return cls(
            retrieval=retrieval or default_deps(),
            llm=llm,
            config=settings.generation,
            model_name=settings.models.main,
        )


@lru_cache(maxsize=1)
def default_answer_deps() -> AnswerDeps:
    return AnswerDeps.from_settings()


# --------------------------------------------------------------------------- pipeline


def generate_answer(
    question: str,
    chunks: Sequence[ScoredChunk | Chunk],
    sink: EventSink | None = None,
    deps: AnswerDeps | None = None,
    *,
    tool_results: Sequence[ToolEvidence] = (),
    history: Sequence[tuple[str, str]] = (),
    extra_system: str = "",
    retrieval: RetrievalTrace | None = None,
    strategy: str | None = None,
    max_tool_chars: int = 6000,
    revision: Sequence[str] = (),
    step_prefix: str | None = None,
) -> Answer:
    """Write a cited answer from already collected ``chunks`` and ``tool_results``.

    Chunks become numbered sources ``[n]``, tool results spotlighted blocks ``[Tn]``.
    Without either, the no-sources message is returned and the LLM is not called. Raises
    :class:`GenerationError` (user-safe message) if the LLM fails.

    ``revision`` (claim verification) lists unsupported sentences of a previous draft that
    the model must drop or correct; ``step_prefix`` replaces the default step-id prefix
    ``generation:<strategy>`` so a second generation in one turn gets its own steps.
    """
    t0 = time.perf_counter()
    sink = sink or NullSink()
    deps = deps or default_answer_deps()
    retrieval_usage = retrieval.token_usage if retrieval is not None else TokenUsage()
    name = strategy or "direct"

    if not chunks and not tool_results:
        sink.token(NO_SOURCES_MESSAGE)
        return Answer(
            question=question,
            text=NO_SOURCES_MESSAGE,
            raw_text=NO_SOURCES_MESSAGE,
            strategy=strategy,
            retrieval=retrieval,
            token_usage=retrieval_usage,
            latency_ms=(time.perf_counter() - t0) * 1000,
        )

    cfg = deps.config
    sources = make_sources(chunks)
    boundary = new_boundary()
    system, user = build_messages(
        question,
        sources,
        boundary,
        cfg.datamarking,
        cfg.datamark_char,
        tool_results=tool_results,
        history=history,
        extra_system=extra_system,
        max_tool_chars=max_tool_chars,
        revision=revision,
    )

    prefix = step_prefix or f"generation:{name}"
    step_id = f"{prefix}:generate"
    sink.step_started(
        step_id,
        "generate",
        {
            "n_sources": len(sources),
            "n_tool_results": len(tool_results),
            "model": deps.model_name,
            "datamarking": cfg.datamarking,
            **({"revision": len(revision)} if revision else {}),
        },
    )
    g0 = time.perf_counter()
    try:
        streamed = deps.llm.stream_text(system, user, sink.token)
    except LLMCallError as exc:
        gen_ms = (time.perf_counter() - g0) * 1000
        logger.warning("Answer generation failed: %s", exc)
        sink.step_finished(step_id, {"error": LLM_FAILED_MESSAGE}, {"latency_ms": round(gen_ms, 1)})
        raise GenerationError(LLM_FAILED_MESSAGE) from exc
    gen_ms = (time.perf_counter() - g0) * 1000
    sink.step_finished(
        step_id,
        {"chars": len(streamed.text)},
        {
            "latency_ms": round(gen_ms, 1),
            "token_usage": streamed.usage.model_dump(),
            "model": streamed.model,
        },
    )

    cite_id = f"{prefix}:cite"
    sink.step_started(cite_id, "cite", {"n_sources": len(sources)})
    parsed = parse_citations(streamed.text, sources, cfg.excerpt_chars, tool_results)
    cite_out: dict[str, Any] = {
        "citations": [c.number for c in parsed.citations],
        "errors": [e.marker for e in parsed.errors],
    }
    if tool_results:
        cite_out["tool_citations"] = [f"T{c.number}" for c in parsed.tool_citations]
    sink.step_finished(
        cite_id,
        cite_out,
        {"n_citations": len(parsed.citations), "n_errors": len(parsed.errors)},
    )

    return Answer(
        question=question,
        text=parsed.text,
        raw_text=parsed.raw_text,
        citations=parsed.citations,
        citation_errors=parsed.errors,
        tool_citations=parsed.tool_citations,
        strategy=strategy,
        retrieval=retrieval,
        model=streamed.model or deps.model_name,
        token_usage=retrieval_usage + streamed.usage,
        generation_token_usage=streamed.usage,
        latency_ms=(time.perf_counter() - t0) * 1000,
        generation_latency_ms=gen_ms,
    )


def answer(
    question: str,
    strategy: StrategyConfig | str,
    sink: EventSink | None = None,
    deps: AnswerDeps | None = None,
) -> Answer:
    """Answer ``question`` from the indexed papers with citations.

    Raises :class:`~mlsec_planner.retrieval.strategies.RetrievalError` for invalid
    questions and :class:`GenerationError` if the LLM fails; both messages are user-safe.
    """
    t0 = time.perf_counter()
    sink = sink or NullSink()
    deps = deps or default_answer_deps()
    result = retrieve(question, strategy, sink, deps.retrieval)
    ans = generate_answer(
        result.question,
        result.chunks,
        sink,
        deps,
        retrieval=result.trace,
        strategy=result.strategy,
    )
    return ans.model_copy(update={"latency_ms": (time.perf_counter() - t0) * 1000})


__all__ = [
    "AnswerDeps",
    "GenerationError",
    "ParsedCitations",
    "answer",
    "author_year_label",
    "citation_ref_name",
    "default_answer_deps",
    "generate_answer",
    "make_excerpt",
    "make_sources",
    "parse_citations",
    "render_with_references",
    "surname",
]
