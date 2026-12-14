"""Cited answer generation: labels, marker parsing, spotlighting prompts, streaming, answer()."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from typing import Any

import openai
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage

from mlsec_planner.config import GenerationConfig
from mlsec_planner.events import RecordingSink
from mlsec_planner.generation.answer import (
    NO_SOURCES_MESSAGE,
    AnswerDeps,
    GenerationError,
    make_sources,
)
from mlsec_planner.generation.answer import (
    answer as generate_answer,
)
from mlsec_planner.ingest.index import ChunkMeta
from mlsec_planner.llm import ChatStreamingLLM, LLMCallError, StreamResult
from mlsec_planner.models import Chunk, ScoredChunk, TokenUsage
from mlsec_planner.retrieval.strategies import RetrievalDeps, StrategyConfig

# --------------------------------------------------------------------------- helpers


def _chunk(
    cid: str,
    text: str = "",
    *,
    authors: Sequence[str] = ("Reza Shokri", "Marco Stronati", "Congzheng Song"),
    year: int | None = 2017,
    title: str = "Membership Inference Attacks against Machine Learning Models",
    section: str | None = "Introduction",
) -> Chunk:
    text = text or f"text of {cid}"
    return Chunk(
        id=cid,
        arxiv_id=cid.split(":")[0],
        title=title,
        authors=list(authors),
        year=year,
        section=section,
        text=text,
        char_start=0,
        char_end=len(text),
    )


SHOKRI = _chunk("1610.05820:0:0", "Shadow models train an attack model for membership inference.")
SHOKRI_2 = _chunk("1610.05820:3:0", "We evaluate on Purchase-100 and Texas hospital data.")
LIRA = _chunk(
    "2112.03570:1:0",
    "The likelihood ratio attack (LiRA) compares the target loss to Gaussians fitted to "
    "losses of IN and OUT shadow models and is evaluated by TPR at low FPR.",
    authors=["Nicholas Carlini", "Steve Chien", "Milad Nasr", "Shuang Song"],
    year=2022,
    title="Membership Inference Attacks From First Principles",
    section="Our Attack",
)


def _sources() -> list[Any]:
    return make_sources([SHOKRI, LIRA, SHOKRI_2])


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


# --------------------------------------------------------------------------- answer()


class FakeIndex:
    """SearchIndex returning fixed dense hits."""

    def __init__(self, chunks: Sequence[Chunk]) -> None:
        self.chunks = list(chunks)

    def dense_search(self, query: str, k: int, *args: Any, **kw: Any) -> list[ScoredChunk]:
        return [
            ScoredChunk(chunk=c, score=1.0 / r, rank=r, source="dense")
            for r, c in enumerate(self.chunks[:k], start=1)
        ]

    def bm25_search(self, query: str, k: int, *args: Any, **kw: Any) -> list[ScoredChunk]:
        return []

    def metadata(self) -> list[ChunkMeta]:
        return []


class FakeStreamingLLM:
    def __init__(self, tokens: Sequence[str], fail: bool = False) -> None:
        self.tokens = list(tokens)
        self.fail = fail
        self.prompts: list[tuple[str, str]] = []

    def stream_text(self, system: str, user: str, on_token: Callable[[str], None]) -> StreamResult:
        self.prompts.append((system, user))
        if self.fail:
            raise LLMCallError("Streaming LLM call failed (APIConnectionError)")
        for t in self.tokens:
            on_token(t)
        return StreamResult(
            text="".join(self.tokens),
            usage=TokenUsage(input_tokens=100, output_tokens=20, total_tokens=120),
            model="fake/model",
        )


STRATEGY = StrategyConfig(name="t", retriever="dense", fetch_k=10, top_k=5)


def test_answer_end_to_end_mocked() -> None:
    tokens = [
        "LiRA fits Gaussians to IN and OUT shadow-model losses ",
        "[2]. Earlier attacks trained an attack ",
        "model on shadow models [1]. Bogus [5].",
    ]
    llm = FakeStreamingLLM(tokens)
    deps = AnswerDeps(RetrievalDeps(FakeIndex([SHOKRI, LIRA])), llm, GenerationConfig(), "cfg/m")
    sink = RecordingSink()
    ans = generate_answer("How does LiRA improve on earlier attacks?", STRATEGY, sink, deps)

    # Raw tokens are streamed unchanged to the sink.
    assert sink.text() == "".join(tokens)
    # Prompt: spotlighted sources with one per-request boundary shared by system and user.
    system, user = llm.prompts[0]
    boundary = re.search(r"<<SRC-([0-9a-f]{8}) id=1 ", user).group(1)  # type: ignore[union-attr]
    assert f"<<END-{boundary}>>" in system and user.count(f"<<END-{boundary}>>") == 2

    assert ans.raw_text.endswith("model on shadow models [1]. Bogus.")
    assert "losses (Carlini et al. 2022 [2])." in ans.text
    assert "shadow models (Shokri et al. 2017 [1])." in ans.text
    assert [(c.number, c.arxiv_id) for c in ans.citations] == [(2, "2112.03570"), (1, "1610.05820")]
    assert [e.number for e in ans.citation_errors] == [5]
    assert ans.strategy == "t" and ans.retrieval is not None
    assert ans.retrieval.strategy == "t" and ans.retrieval.stages
    assert ans.model == "fake/model"
    assert ans.generation_token_usage.total_tokens == 120
    assert ans.token_usage.total_tokens == 120  # no LLM tokens spent in dense retrieval
    assert ans.latency_ms >= ans.generation_latency_ms >= 0

    steps = [e.data["step_id"] for e in sink.events if e.kind == "step_started"]
    assert steps[-2:] == ["generation:t:generate", "generation:t:cite"]
    cite = [e for e in sink.events if e.kind == "step_finished"][-1]
    assert cite.data["output"] == {"citations": [2, 1], "errors": ["[5]"]}


def test_answer_without_sources_skips_llm() -> None:
    llm = FakeStreamingLLM(["unused"])
    deps = AnswerDeps(RetrievalDeps(FakeIndex([])), llm)
    sink = RecordingSink()
    ans = generate_answer("Anything about DP-SGD?", STRATEGY, sink, deps)
    assert llm.prompts == []
    assert ans.text == NO_SOURCES_MESSAGE and "arXiv search tool" in ans.text
    assert ans.citations == [] and sink.text() == NO_SOURCES_MESSAGE


def test_answer_llm_failure_is_friendly() -> None:
    deps = AnswerDeps(RetrievalDeps(FakeIndex([SHOKRI])), FakeStreamingLLM([], fail=True))
    with pytest.raises(GenerationError) as exc_info:
        generate_answer("How do shadow models work?", STRATEGY, None, deps)
    msg = str(exc_info.value)
    assert "try again" in msg and "APIConnectionError" not in msg and "Traceback" not in msg


def test_render_with_references_uses_element_names() -> None:
    from mlsec_planner.generation.answer import citation_ref_name, render_with_references
    from mlsec_planner.models import Citation, ToolCitation

    c1 = Citation(
        number=1,
        chunk_id="a:1:0",
        arxiv_id="1610.05820",
        label="Shokri et al. 2017",
        title="MIA",
        url="https://arxiv.org/abs/1610.05820",
    )
    c3 = c1.model_copy(update={"number": 3, "label": "Yeom et al. 2018", "chunk_id": "b:1:0"})
    raw = "Shadow models [1][3]. Loss threshold[3]. Epsilon is 8 [T1]. Bogus [9]."
    out = render_with_references(raw, [c1, c3], [ToolCitation(number=1, name="dp", ok=True)])
    assert citation_ref_name(c1) == "[1] Shokri et al. 2017"
    assert out == (
        "Shadow models ([1] Shokri et al. 2017; [3] Yeom et al. 2018). "
        "Loss threshold ([3] Yeom et al. 2018). Epsilon is 8 (dp [T1]). Bogus."
    )
