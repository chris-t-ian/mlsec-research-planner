"""build_judge_context chooses passages by scorer relevance (D25)."""

from __future__ import annotations

import logging

import contract_factories as f
import pytest

from mlsec_planner.agent.planner import nodes
from mlsec_planner.agent.planner.deps import JudgeContextDeps
from mlsec_planner.agent.planner.passage_scorer import RerankerPassageScorer
from mlsec_planner.agent.planner.wiring import passage_scorer
from mlsec_planner.config import Settings
from mlsec_planner.contracts import Passage
from mlsec_planner.events import NullSink

CAP = 3
cfg = Settings().planner.model_copy(
    update={"judge_max_papers": 2, "judge_max_passages_per_paper": CAP}
)
SETTINGS = Settings().model_copy(update={"planner": cfg})


class FakeScorer:
    name = "fake"

    def __init__(self, table: dict[str, list[float]] | None = None, fail: bool = False):
        self.table = table or {}
        self.fail = fail
        self.queries: list[str] = []
        self.n = 0

    def score(self, queries: list[str], passages: list[Passage]) -> list[float]:
        if self.fail:
            raise RuntimeError("boom")
        self.queries = queries
        self.n = len(passages)
        # max over queries of per-query scores keyed by passage id
        return [max(self.table.get(p.passage_id, [0.0])) for p in passages]


def _ctx(passages, scorer, papers=None):
    papers = papers or [f.paper("local:a"), f.paper("local:b")]
    state = f.planner_state(literature=f.merged(papers=papers, passages=passages))
    out = nodes.build_judge_context(state, JudgeContextDeps(SETTINGS, NullSink(), scorer))
    return out["judge_context"]


def _dev01() -> list[Passage]:
    # one paper, 4 passages; the relevant one (#3) has the lowest source score
    scores = [0.9, 0.8, 0.7, 0.1]
    return [
        f.passage(f"local:a#{i}", "local:a", f"text {i} " * 3, score=s)
        for i, s in enumerate(scores)
    ]


def test_relevant_passage_last_by_source_score_is_selected() -> None:
    scorer = FakeScorer({"local:a#3": [0.99]})
    ctx = _ctx(_dev01(), scorer)
    ids = [p.passage_id for p in ctx.passages]
    assert ids == ["local:a#3", "local:a#0", "local:a#1"]  # ties in original order


def test_queries_are_idea_plus_subquestions_and_max_over_queries() -> None:
    plan = f.research_plan()
    scorer = FakeScorer({"local:a#2": [0.1, 0.8, 0.2], "local:a#1": [0.5, 0.5, 0.5]})
    ctx = _ctx(_dev01(), scorer)
    assert scorer.queries == [plan.idea, *(q.question for q in plan.plan.sub_questions)]
    assert [p.passage_id for p in ctx.passages][:2] == ["local:a#2", "local:a#1"]


def test_reranker_adapter_takes_max_over_queries() -> None:
    class R:
        def score(self, query: str, texts):
            return [float(len(query) * (t == "x")) for t in texts]

    s = RerankerPassageScorer(R())
    ps = [f.passage("local:a#0", "local:a", "x" * 20), f.passage("local:a#1", "local:a", "y" * 20)]
    ps[0] = ps[0].model_copy(update={"text": "x"})
    assert s.score(["ab", "abcd"], ps) == [4.0, 0.0]


def test_ties_are_stable() -> None:
    ctx = _ctx(_dev01(), FakeScorer())
    assert [p.passage_id for p in ctx.passages] == ["local:a#0", "local:a#1", "local:a#2"]


def test_scorer_exception_falls_back_with_warning(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        ctx = _ctx(_dev01(), FakeScorer(fail=True))
    assert [p.passage_id for p in ctx.passages] == ["local:a#0", "local:a#1", "local:a#2"]
    assert "scorer failed" in caplog.text


def test_papers_unchanged_by_scorer() -> None:
    passages = _dev01() + [
        f.passage(f"local:b#{i}", "local:b", f"other {i} " * 3, score=0.05) for i in range(4)
    ]
    papers = [f.paper("local:a"), f.paper("local:b")]
    plain = _ctx(passages, None, papers)
    scored = _ctx(passages, FakeScorer({"local:b#3": [5.0]}), papers)
    assert [p.paper_id for p in plain.papers] == [p.paper_id for p in scored.papers]


def test_scorer_only_sees_papers_needing_a_cut_and_reports_event() -> None:
    events: list[tuple] = []

    class Sink(NullSink):
        def step_finished(self, step_id, output, metadata=None):
            events.append((step_id, metadata))

    passages = [*_dev01(), f.passage("local:b#0", "local:b", "short text b", score=0.2)]
    scorer = FakeScorer()
    state = f.planner_state(
        literature=f.merged(papers=[f.paper("local:a"), f.paper("local:b")], passages=passages)
    )
    nodes.build_judge_context(state, JudgeContextDeps(SETTINGS, Sink(), scorer))
    assert scorer.n == 4
    assert events[-1][1]["passages_reranked"] == 4
    assert events[-1][1]["passage_scorer"] == "fake"


def test_wiring_builds_one_cross_encoder_from_settings_without_loading() -> None:
    s = passage_scorer(Settings(), None)
    assert isinstance(s, RerankerPassageScorer)
    assert s._reranker.model_name == Settings().retrieval.reranker_model
    assert s._reranker._model is None  # lazy


@pytest.mark.integration
def test_production_scorer_loads_configured_reranker() -> None:
    s = passage_scorer(Settings(), None)
    p = [f.passage("local:a#0", "local:a", "Distance to closest record attacks on synthetic data")]
    assert len(s.score(["DCR membership inference"], p)) == 1


def test_scorer_failure_is_exposed_in_metadata() -> None:
    events: list[tuple] = []

    class Sink(NullSink):
        def step_finished(self, step_id, output, metadata=None):
            events.append((step_id, metadata))

    class Boom(FakeScorer):
        def score(self, queries, passages):
            raise RuntimeError("model missing")

    state = f.planner_state(literature=f.merged(papers=[f.paper("local:a")], passages=_dev01()))
    nodes.build_judge_context(state, JudgeContextDeps(SETTINGS, Sink(), Boom()))
    assert events[-1][1]["passage_scorer_failed"] is True
    assert events[-1][1]["passages_reranked"] == 0
    nodes.build_judge_context(state, JudgeContextDeps(SETTINGS, Sink(), None))
    assert events[-1][1]["passage_scorer_failed"] is False


def test_wiring_reranker_off_means_no_scorer(caplog: pytest.LogCaptureFixture) -> None:
    class NoRerank:
        reranker = None

    with caplog.at_level("INFO"):
        assert passage_scorer(Settings(), NoRerank()) is None  # type: ignore[arg-type]
    assert "Reranker is off" in caplog.text


def test_wiring_shares_the_retrieval_reranker() -> None:
    class R:
        def score(self, q, texts):
            return [0.0] * len(texts)

    class Retrieval:
        reranker = R()

    s = passage_scorer(Settings(), Retrieval())  # type: ignore[arg-type]
    assert isinstance(s, RerankerPassageScorer) and s._reranker is Retrieval.reranker
