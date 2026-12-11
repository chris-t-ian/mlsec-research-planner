"""Judge context, NoveltyOut cross-checks and the NoveltyAssessment record."""

from __future__ import annotations

from typing import Any

import pytest
from contract_factories import (
    PAPER_A,
    PAPER_B,
    PASSAGE_A,
    PASSAGE_B,
    assessment,
    closest_work_data,
    judge_context,
    novelty_out,
    novelty_out_data,
    paper,
    passage,
    quote,
)
from pydantic import ValidationError

from mlsec_planner.contracts import (
    JudgeContext,
    NoveltyOut,
    Source,
    Verdict,
)


def _validate(data: dict[str, Any]) -> NoveltyOut:
    return NoveltyOut.model_validate(data, context=judge_context().validation_ctx().as_dict())


# ------------------------------------------------------------------------------ JudgeContext


def test_judge_context_valid() -> None:
    ctx = judge_context().validation_ctx()
    assert ctx.known_paper_ids == {PAPER_A, PAPER_B}
    assert ctx.passage_to_paper == {PASSAGE_A: PAPER_A, PASSAGE_B: PAPER_B}


def test_judge_context_rejects_orphan_passage() -> None:
    with pytest.raises(ValidationError, match="passages without a paper in context"):
        JudgeContext(papers=[paper(PAPER_A)], passages=[passage(PASSAGE_B, PAPER_B)])


# ---------------------------------------------------------------- NoveltyOut with context


def test_novelty_out_valid_with_context() -> None:
    out = _validate(novelty_out_data())
    assert out.closest_work[0].paper_id == PAPER_A


def test_novelty_out_rejects_unknown_paper() -> None:
    data = novelty_out_data(closest_work=[closest_work_data(paper_id="local:paper_zzz")])
    with pytest.raises(ValidationError, match="was not in the judge context"):
        _validate(data)


def test_novelty_out_rejects_unknown_passage() -> None:
    cw = closest_work_data(quotes=[{"passage_id": "local:paper_a#99", "quote": "x" * 30}])
    with pytest.raises(ValidationError, match=r"passage_id local:paper_a#99 was not in"):
        _validate(novelty_out_data(closest_work=[cw]))


def test_novelty_out_rejects_passage_of_other_paper() -> None:
    cw = closest_work_data(quotes=[{"passage_id": PASSAGE_B, "quote": "x" * 30}])
    with pytest.raises(ValidationError, match=f"belongs to {PAPER_B}, not {PAPER_A}"):
        _validate(novelty_out_data(closest_work=[cw]))


@pytest.mark.parametrize("verdict", [Verdict.ALREADY_DONE, Verdict.PARTIALLY_DONE])
def test_novelty_out_evidence_required(verdict: Verdict) -> None:
    with pytest.raises(ValidationError, match="needs at least one closest_work"):
        _validate(novelty_out_data(verdict=verdict, closest_work=[]))


def test_novelty_out_no_prior_work_needs_no_evidence() -> None:
    out = _validate(novelty_out_data(verdict=Verdict.NO_PRIOR_WORK_FOUND, closest_work=[]))
    assert out.closest_work == []


# --------------------------------------------------------------------- NoveltyAssessment

NO_PRIOR = novelty_out(verdict=Verdict.NO_PRIOR_WORK_FOUND, closest_work=[], confidence="high")


def test_assessment_rejects_high_confidence_not_found_with_failed_source() -> None:
    with pytest.raises(ValidationError, match="confidence must be capped at medium"):
        assessment(judgement=NO_PRIOR, confidence="high", sources_failed=[Source.OPENALEX])


def test_assessment_allows_capped_confidence_with_failed_source() -> None:
    a = assessment(judgement=NO_PRIOR, confidence="medium", sources_failed=[Source.OPENALEX])
    assert a.confidence == "medium"


def test_assessment_rejects_raised_confidence() -> None:
    with pytest.raises(ValidationError, match="can only be lowered"):
        assessment(judgement=novelty_out(confidence="medium"), confidence="high")


def test_assessment_rejects_more_judged_than_retrieved() -> None:
    with pytest.raises(ValidationError, match="cannot judge more papers than were retrieved"):
        assessment(n_papers_retrieved=1)


def test_assessment_rejects_duplicate_judged_ids() -> None:
    with pytest.raises(ValidationError, match="unique"):
        assessment(judged_paper_ids=[PAPER_A, PAPER_A])


def test_assessment_verified_when_a_quote_survives() -> None:
    assert assessment().verified


def test_assessment_unverified_when_all_quotes_failed() -> None:
    a = assessment(failed_quotes=[quote()])
    assert not a.verified
    assert "UNVERIFIED" in a.label


def test_assessment_not_found_is_always_verified() -> None:
    a = assessment(judgement=NO_PRIOR, confidence="high")
    assert a.verified
    assert "UNVERIFIED" not in a.label


def test_label_not_found_plural() -> None:
    a = assessment(judgement=NO_PRIOR, confidence="high", n_papers_retrieved=7)
    assert a.label.startswith("No prior work found among 2 papers judged")
    assert "from 7 retrieved" in a.label
    assert "sources: local_kb, arxiv" in a.label
    assert "unavailable:" not in a.label


def test_label_not_found_singular() -> None:
    a = assessment(judgement=NO_PRIOR, confidence="high", judged_paper_ids=[PAPER_A])
    assert "among 1 paper judged" in a.label


def test_label_lists_unavailable_sources() -> None:
    a = assessment(
        judgement=NO_PRIOR,
        confidence="medium",
        sources_failed=[Source.SEMANTIC_SCHOLAR, Source.OPENALEX],
    )
    assert "unavailable: semantic_scholar, openalex" in a.label


def test_label_evidence_verdict() -> None:
    a = assessment()
    assert a.label.startswith("Partially done")
    assert "UNVERIFIED" not in a.label
    assert "papers judged" not in a.label


def test_label_never_says_novel() -> None:
    for a in (assessment(), assessment(judgement=NO_PRIOR, confidence="high")):
        assert "novel" not in a.label.lower()


# ------------------------------------------------- v1.0.5: uncovered_dimension, quote bound


def test_uncovered_dimension_is_required_and_in_llm_schema() -> None:
    data = novelty_out_data()
    del data["uncovered_dimension"]
    with pytest.raises(ValidationError, match="uncovered_dimension"):
        _validate(data)
    schema = NoveltyOut.model_json_schema()
    assert "uncovered_dimension" in schema["required"]
    assert set(schema["properties"]["uncovered_dimension"]["enum"]) == {
        "method_family",
        "threat_model",
        "target",
        "measured_quantity",
        "none",
    }


def test_uncovered_dimension_rejects_unknown_value() -> None:
    with pytest.raises(ValidationError):
        _validate(novelty_out_data(uncovered_dimension="dataset"))


@pytest.mark.parametrize(
    ("verdict", "dimension", "conflict"),
    [
        (Verdict.PARTIALLY_DONE, "none", True),
        (Verdict.PARTIALLY_DONE, "target", False),
        (Verdict.ALREADY_DONE, "none", False),
        (Verdict.ALREADY_DONE, "method_family", True),
        (Verdict.NO_PRIOR_WORK_FOUND, "none", False),
        (Verdict.NO_PRIOR_WORK_FOUND, "threat_model", False),
    ],
)
def test_dimension_conflict(verdict: Verdict, dimension: str, conflict: bool) -> None:
    extra: dict[str, Any] = {"closest_work": []} if verdict == Verdict.NO_PRIOR_WORK_FOUND else {}
    out = _validate(novelty_out_data(verdict=verdict, uncovered_dimension=dimension, **extra))
    problem = out.dimension_conflict()
    assert (problem is not None) == conflict
    if problem is not None:
        assert dimension in problem and str(verdict) in problem


def test_dimension_conflict_does_not_invalidate_the_answer() -> None:
    out = _validate(novelty_out_data(verdict=Verdict.PARTIALLY_DONE, uncovered_dimension="none"))
    assert out.verdict == Verdict.PARTIALLY_DONE


def test_quote_sanity_bound_is_2000() -> None:
    long_quote = "x" * 2000
    cw = closest_work_data(quotes=[{"passage_id": PASSAGE_A, "quote": long_quote}])
    assert _validate(novelty_out_data(closest_work=[cw])).closest_work[0].quotes[0].quote == (
        long_quote
    )
    cw = closest_work_data(quotes=[{"passage_id": PASSAGE_A, "quote": "x" * 2001}])
    with pytest.raises(ValidationError, match="at most 2000 characters"):
        _validate(novelty_out_data(closest_work=[cw]))
