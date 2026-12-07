"""Reranker input budget: query truncation (fake tokenizers) and real chunks (integration)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import pytest

from mlsec_planner.config import RetrievalConfig, get_settings
from mlsec_planner.retrieval.rerank import (
    PAIR_SPECIAL_TOKENS,
    CrossEncoderReranker,
    reranker_chunk_budget,
    truncate_query,
)


@dataclass
class _Encoding:
    ids: list[int]
    offsets: list[tuple[int, int]]


class _WhitespaceBackend:
    """One token per whitespace-separated word, with character offsets."""

    def encode(self, text: str, add_special_tokens: bool = True) -> _Encoding:
        assert not add_special_tokens
        offsets, pos = [], 0
        for word in text.split():
            start = text.index(word, pos)
            pos = start + len(word)
            offsets.append((start, pos))
        return _Encoding(ids=list(range(len(offsets))), offsets=offsets)


class _FakeTokenizer:
    backend_tokenizer = _WhitespaceBackend()


class _MergingBackend(_WhitespaceBackend):
    """Counts a trailing 'x' as an extra token, so a prefix can grow on re-tokenizing."""

    def encode(self, text: str, add_special_tokens: bool = True) -> _Encoding:
        enc = super().encode(text, add_special_tokens)
        if text.endswith("x"):
            enc.ids.append(len(enc.ids))
            enc.offsets.append((len(text), len(text)))
        return enc


class _MergingTokenizer:
    backend_tokenizer = _MergingBackend()


@dataclass
class _FakeCrossEncoder:
    tokenizer: Any = field(default_factory=_FakeTokenizer)
    pairs: list[tuple[str, str]] = field(default_factory=list)

    def predict(self, pairs: Sequence[tuple[str, str]], **_: Any) -> list[float]:
        self.pairs.extend(pairs)
        return [float(len(t)) for _, t in pairs]


def test_short_query_is_unchanged() -> None:
    assert truncate_query("what is LiRA", _FakeTokenizer(), 3) == "what is LiRA"


def test_long_query_is_cut_at_a_token_boundary() -> None:
    assert truncate_query("one two  three four five", _FakeTokenizer(), 3) == "one two  three"


def test_cut_query_shrinks_until_it_fits_after_retokenizing() -> None:
    # "a b x" would re-tokenize to 4 tokens, so one more word is dropped.
    assert truncate_query("a b x d", _MergingTokenizer(), 3) == "a b"


def test_reranker_truncates_the_query_but_never_the_chunk() -> None:
    reranker = CrossEncoderReranker("fake", query_max_tokens=2)
    model = _FakeCrossEncoder()
    reranker._model = model
    chunk = "a long chunk " * 50

    scores = reranker.score("how do shadow models work", [chunk, "short"])

    assert model.pairs == [("how do", chunk), ("how do", "short")]
    assert scores == [float(len(chunk)), 5.0]


def test_from_config_passes_the_query_cap() -> None:
    cfg = RetrievalConfig(reranker_query_max_tokens=17)
    assert CrossEncoderReranker.from_config(cfg)._query_max_tokens == 17


def test_chunk_budget_subtracts_specials_and_query_cap() -> None:
    cfg = RetrievalConfig(reranker_max_length=512, reranker_query_max_tokens=64)
    assert reranker_chunk_budget(cfg) == 512 - PAIR_SPECIAL_TOKENS - 64 == 444


PERCENTILE = 0.99


@pytest.mark.integration
def test_real_chunks_fit_reranker_budget() -> None:
    """Chunk every downloaded paper in data/raw with the configured settings and count the
    reranker input (section title + chunk text, as :func:`rerank_text` builds it) with the
    reranker's own tokenizer. Downloads both tokenizers on first run.

    The reranker's tokenizer counts more tokens than the embedding model's (about 1.1x, up
    to ~2.7x on base64 or symbol-heavy text), so some chunks exceed the worst-case budget and
    lose their tail in the reranker; that is accepted. Required: the 99th percentile of the
    reranker input fits next to the special tokens (``reranker_max_length - 4``).
    """
    from mlsec_planner.ingest.arxiv_fetch import META_FILE, PDF_FILE
    from mlsec_planner.ingest.chunking import (
        chunk_document,
        counter_from_tokenizer,
        load_model_tokenizer,
        model_token_counter,
    )
    from mlsec_planner.ingest.process import IngestError, parse_paper
    from mlsec_planner.models import Chunk, Paper, ScoredChunk
    from mlsec_planner.retrieval.rerank import rerank_text

    settings = get_settings()
    r = settings.retrieval
    raw = settings.paths.resolve().raw_dir
    dirs = sorted(d for d in raw.iterdir() if (d / META_FILE).is_file()) if raw.is_dir() else []
    dirs = [d for d in dirs if (d / PDF_FILE).is_file()]
    if not dirs:
        pytest.skip(f"no downloaded papers in {raw}")

    rr_tok = load_model_tokenizer(r.reranker_model)
    assert rr_tok.num_special_tokens_to_add(pair=True) == PAIR_SPECIAL_TOKENS
    assert r.reranker_max_length <= rr_tok.model_max_length
    count_rr = counter_from_tokenizer(rr_tok)
    count_emb = model_token_counter(r.embedding_model)
    budget = reranker_chunk_budget(r)

    chunks: list[Chunk] = []
    for d in dirs:
        meta = json.loads((d / META_FILE).read_text(encoding="utf-8"))
        meta["topic"] = "other"  # stored topics may predate the current Topic list
        paper = Paper.model_validate(meta)
        try:
            doc, findings, _ = parse_paper(d, paper.arxiv_id)
        except IngestError:
            continue
        chunks += chunk_document(doc, paper, findings, settings.chunking, count_emb)
    assert chunks

    max_emb = max(count_emb(c.text) for c in chunks)
    max_rr_text = max(count_rr(c.text) for c in chunks)
    rr_inputs = [rerank_text(ScoredChunk(chunk=c, score=0.0, rank=1, source="rrf")) for c in chunks]
    rr_counts = sorted(count_rr(t) for t in rr_inputs)
    max_rr = rr_counts[-1]
    p99 = rr_counts[min(len(rr_counts) - 1, int(PERCENTILE * len(rr_counts)))]
    over_budget = sum(n > budget for n in rr_counts)
    ratio = max(count_rr(c.text) / max(count_emb(c.text), 1) for c in chunks)
    limit = r.reranker_max_length - PAIR_SPECIAL_TOKENS
    print(
        f"\npapers={len(dirs)} chunks={len(chunks)} max_embedding_tokens={max_emb} "
        f"max_reranker_tokens(text)={max_rr_text} max_reranker_tokens(section+text)={max_rr} "
        f"p99_reranker_tokens={p99} max_ratio={ratio:.3f} "
        f"ratio_of_maxima={max_rr_text / max_emb:.3f} budget={budget} "
        f"over_budget={over_budget} ({100 * over_budget / len(chunks):.2f}%)"
    )
    assert max_emb <= settings.chunking.max_tokens
    assert p99 <= limit
