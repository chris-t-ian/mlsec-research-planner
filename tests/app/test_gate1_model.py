"""Gate 1 view model and Markdown (pure, offline)."""

from __future__ import annotations

import re

import pytest
from card_fixtures import already_done_assessment
from contract_factories import assessment, closest_work_data, gate1_request, plan_out, research_plan
from gate1_model import (
    CONTINUE_DESIGN_ANYWAY,
    CONTINUE_FIRST,
    REFINE_UNAVAILABLE,
    Gate1Action,
    actions_text,
    build_gate1_view,
    decision_for_gate1,
    gate1_markdown,
)
from pydantic import ValidationError

EVIL = "<script>alert(1)</script> [x](javascript:1) **b** <img src=x onerror=1> | pipe"


def test_first_pass_renders_every_plan_field() -> None:
    req = gate1_request()
    md = gate1_markdown(build_gate1_view(req))
    plan = req.plan.plan
    assert "pivot 0" in md and "pivots left 2" in md
    assert "membership_inference" in md
    assert plan.restated_idea.rstrip(".") in md
    for term in plan.key_terms:
        assert term in md
    for q in plan.sub_questions:
        assert q.id in md and q.question in md and q.rationale in md
        for s in q.search_queries:
            assert s in md
    for a in plan.assumptions:
        assert a in md
    assert "Verdict so far" not in md
    assert CONTINUE_FIRST in actions_text(build_gate1_view(req))


def test_topic_none_and_avoid_ids() -> None:
    req = gate1_request(
        plan=research_plan(plan=plan_out(topic=None), avoid_paper_ids=["arxiv:2101.00001"])
    )
    md = gate1_markdown(build_gate1_view(req))
    assert "**Topic:** unsure" in md
    assert "arxiv:2101.00001" in md.replace("\\", "")


def test_verdict_block_and_design_anyway() -> None:
    a = already_done_assessment()
    view = build_gate1_view(gate1_request(assessment=a, pivots_left=1))
    md = gate1_markdown(view)
    assert "Verdict so far" in md
    assert a.label.replace("\\", "") in md.replace("\\", "")
    cw = a.judgement.closest_work[0]
    assert cw.quotes[0].quote.replace("\\", "") in md.replace("\\", "")
    assert "verified:" in md
    assert CONTINUE_DESIGN_ANYWAY in actions_text(view)


def test_unverified_quote_is_struck_through() -> None:
    a = assessment()
    bad = a.judgement.closest_work[0].quotes[0]
    a = a.model_copy(update={"failed_quotes": [bad]})
    md = gate1_markdown(build_gate1_view(gate1_request(assessment=a)))
    assert "not found in source" in md and "~~" in md


def test_error_banner() -> None:
    md = gate1_markdown(build_gate1_view(gate1_request(error="refine needs text")))
    assert md.startswith("**Error:** refine needs text")


def test_no_pivots_left_hides_refine_with_explicit_line() -> None:
    view = build_gate1_view(gate1_request(pivots_left=0))
    assert view.actions == (Gate1Action.CONTINUE, Gate1Action.STOP)
    assert REFINE_UNAVAILABLE in actions_text(view)
    with pytest.raises(ValueError):
        decision_for_gate1("refine", "new idea", 0)


def test_injection_renders_literally() -> None:
    cw = closest_work_data(overlap=EVIL, difference=EVIL)
    cw["quotes"][0]["quote"] = EVIL
    a = assessment()
    a = a.model_copy(
        update={
            "judgement": a.judgement.model_copy(
                update={"closest_work": [type(a.judgement.closest_work[0])(**cw)]}
            )
        }
    )
    plan = research_plan(
        idea=EVIL,
        plan=plan_out(
            restated_idea=EVIL + " restated idea text padding",
            key_terms=[EVIL],
            assumptions=[EVIL],
        ),
    )
    md = gate1_markdown(build_gate1_view(gate1_request(plan=plan, assessment=a, error=EVIL)))
    assert not re.search(r"(?<!\\)[<\[]", md)  # every angle and square bracket is escaped
    assert "\\<script" in md and "\\[x\\]" in md


def test_decisions() -> None:
    assert decision_for_gate1("continue", None, 2).action == "continue"
    assert decision_for_gate1("stop", None, 0).action == "stop"
    d = decision_for_gate1("refine", "  better idea  ", 1)
    assert d.action == "refine" and d.refined_idea == "better idea"
    with pytest.raises(ValidationError):
        decision_for_gate1("refine", "   ", 1)
    with pytest.raises(ValueError):
        decision_for_gate1("explode", None, 1)
