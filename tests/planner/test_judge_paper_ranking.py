"""planner.judge_paper_ranking: "score" (default, unchanged) and "rerank" (D42)."""

from __future__ import annotations

import logging
from typing import Any

import contract_factories as f
import pytest

from mlsec_planner.agent.planner import nodes
from mlsec_planner.agent.planner.deps import JudgeContextDeps
from mlsec_planner.config import Settings
from mlsec_planner.contracts import Passage
from mlsec_planner.events import NullSink


def _settings(mode: str, max_papers: int = 2, cap: int = 2) -> Settings:
    cfg = Settings().planner.model_copy(
        update={
            "judge_max_papers": max_papers,
            "judge_max_passages_per_paper": cap,
            "judge_paper_ranking": mode,
        }
    )
    return Settings().model_copy(update={"planner": cfg})


class Scorer:
    name = "fake"

    def __init__(self, table: dict[str, float], fail: bool = False) -> None:
        self.table = table
        self.fail = fail
        self.calls: list[int] = []

    def score(self, queries: list[str], passages: list[Passage]) -> list[float]:
        self.calls.append(len(passages))
        if self.fail:
            raise RuntimeError("boom")
        return [self.table.get(p.passage_id, 0.0) for p in passages]


class Sink(NullSink):
    def __init__(self) -> None:
        self.finished: list[dict[str, Any]] = []

    def step_finished(self, step_id: str, output: Any, metadata: Any = None) -> None:
        self.finished.append(dict(metadata or {}))


def _lit():  # type: ignore[no-untyped-def]
    papers = [f.paper(f"local:{c}") for c in "abc"]
    passages = [
        f.passage("local:a#0", "local:a", "aaaa " * 4, score=0.9),
        f.passage("local:b#0", "local:b", "bbbb " * 4, score=0.5),
        f.passage("local:c#0", "local:c", "cccc " * 4, score=0.1),
        f.passage("local:c#1", "local:c", "cccd " * 4, score=0.05),
        f.passage("local:c#2", "local:c", "ccce " * 4, score=0.02),
    ]
    return papers, passages


def _run(mode: str, scorer, sink=None, **kw):  # type: ignore[no-untyped-def]
    papers, passages = _lit()
    state = f.planner_state(literature=f.merged(papers=papers, passages=passages))
    deps = JudgeContextDeps(_settings(mode, **kw), sink or NullSink(), scorer)
    return nodes.build_judge_context(state, deps)["judge_context"]


def test_default_is_score() -> None:
    assert Settings().planner.judge_paper_ranking == "score"


def test_score_mode_ignores_scorer_for_papers_and_scores_only_over_cap() -> None:
    scorer = Scorer({"local:c#2": 0.99})
    ctx = _run("score", scorer)
    assert [p.paper_id for p in ctx.papers] == ["local:a", "local:b"]
    assert scorer.calls == []  # c is cut before scoring; a and b are within the cap


def test_score_mode_identical_with_and_without_scorer() -> None:
    assert _run("score", Scorer({})).model_dump() == _run("score", None).model_dump()
    big = _run("score", Scorer({"local:c#2": 0.99}), max_papers=3)
    assert [p.paper_id for p in big.papers] == [
        "local:a",
        "local:b",
        "local:c",
    ]  # scorer: passages only


def test_rerank_orders_papers_by_max_relevance_over_all_passages() -> None:
    scorer = Scorer({"local:c#2": 0.99, "local:a#0": 0.3, "local:b#0": 0.2})
    ctx = _run("rerank", scorer)
    assert [p.paper_id for p in ctx.papers] == ["local:c", "local:a"]  # cut to 2 of 3
    assert [p.passage_id for p in ctx.passages if p.paper_id == "local:c"] == [
        "local:c#2",
        "local:c#0",
    ]
    assert scorer.calls == [5]  # each passage scored once, in one call


def test_rerank_ties_keep_score_mode_order_not_retrieval_position() -> None:
    papers, passages = _lit()
    papers = [papers[2], papers[1], papers[0]]  # retrieval order c, b, a
    state = f.planner_state(literature=f.merged(papers=papers, passages=passages))
    deps = JudgeContextDeps(_settings("rerank", max_papers=3), NullSink(), Scorer({}))
    ctx = nodes.build_judge_context(state, deps)["judge_context"]
    # all relevance 0.0 -> source-score order a (0.9), b (0.5), c (0.1)
    assert [p.paper_id for p in ctx.papers] == ["local:a", "local:b", "local:c"]


def test_rerank_leaves_passage_selection_of_small_papers_unchanged() -> None:
    papers = [f.paper("local:a")]
    passages = [
        f.passage("local:a#0", "local:a", "aaaa " * 4, score=0.9),
        f.passage("local:a#1", "local:a", "bbbb " * 4, score=0.5),
    ]
    state = f.planner_state(literature=f.merged(papers=papers, passages=passages))
    deps = JudgeContextDeps(_settings("rerank", cap=3), NullSink(), Scorer({"local:a#1": 0.9}))
    out = nodes.build_judge_context(state, deps)
    assert [p.passage_id for p in out["judge_context"].passages] == ["local:a#0", "local:a#1"]


def test_rerank_without_scorer_falls_back_to_score_and_says_so(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sink = Sink()
    with caplog.at_level(logging.WARNING):
        ctx = _run("rerank", None, sink)
    assert ctx.model_dump() == _run("score", None).model_dump()
    assert sink.finished[-1]["paper_ranking"] == "score (fallback)"
    assert len([r for r in caplog.records if "judge_paper_ranking" in r.message]) == 1


def test_rerank_scorer_failure_falls_back_once(caplog: pytest.LogCaptureFixture) -> None:
    scorer = Scorer({}, fail=True)
    sink = Sink()
    with caplog.at_level(logging.WARNING):
        ctx = _run("rerank", scorer, sink)
    assert [p.paper_id for p in ctx.papers] == ["local:a", "local:b"]
    assert scorer.calls == [5]  # not called a second time
    assert sink.finished[-1]["paper_ranking"] == "score (fallback)"
    assert sink.finished[-1]["passage_scorer_failed"] is True
    assert len([r for r in caplog.records if "judge_paper_ranking" in r.message]) == 1


def test_paper_ranking_metadata_for_both_modes() -> None:
    s1, s2 = Sink(), Sink()
    _run("score", Scorer({}), s1)
    _run("rerank", Scorer({}), s2)
    assert s1.finished[-1]["paper_ranking"] == "score"
    assert s2.finished[-1]["paper_ranking"] == "rerank"
