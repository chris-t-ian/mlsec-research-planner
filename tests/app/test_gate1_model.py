"""Gate 1 view model and Markdown (pure, offline)."""

from __future__ import annotations

import re

import pytest
from card_fixtures import already_done_assessment
from card_markdown import strip_sources
from card_model import topic_label
from contract_factories import assessment, closest_work_data, gate1_request, plan_out, research_plan
from gate1_model import (
    REFINE_UNAVAILABLE,
    Gate1Action,
    actions_text,
    build_gate1_view,
    decision_for_gate1,
    gate1_markdown,
    question_label,
)
from pydantic import ValidationError

FIRST_PASS_TEXT = (
    "Your research plan is ready. It is shown in the panel on the right. "
    "Start the search with this plan, refine your idea, or stop."
)
EVIL = "<script>alert(1)</script> [x](javascript:1) **b** <img src=x onerror=1> | pipe"


def test_first_pass_renders_every_plan_field() -> None:
    req = gate1_request()
    md = gate1_markdown(build_gate1_view(req))
    plan = req.plan.plan
    assert "pivot" not in md and "Gate 1" not in md
    assert "**Topic:** Membership inference" in md
    assert "membership_inference" not in md and "q1" not in md
    assert "**Question 1**" in md and "**Question 2**" in md
    assert plan.restated_idea.rstrip(".") in md
    for term in plan.key_terms:
        assert term in md
    for q in plan.sub_questions:
        assert q.question in md and q.rationale in md
        for s in q.search_queries:
            assert s in md
    for a in plan.assumptions:
        assert a in md
    assert "Verdict so far" not in md
    assert actions_text(build_gate1_view(req)) == FIRST_PASS_TEXT


def test_developer_view_keeps_pivot_counters_and_ids() -> None:
    md = gate1_markdown(build_gate1_view(gate1_request()), developer=True)
    assert "Gate 1 · pivot 0 · pivots left 2" in md
    assert "Membership inference (membership_inference)" in md
    assert "Question 1 (q1)" in md


def test_labels_and_fallbacks() -> None:
    assert topic_label("steering") == "Steering"
    assert topic_label("some_new_topic") == "Some new topic"
    assert question_label("q3", 0) == "Question 3"
    assert question_label("custom", 1) == "Question 2"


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
    assert strip_sources(a.label).replace("\\", "") in md.replace("\\", "")
    assert "(sources:" not in md
    cw = a.judgement.closest_work[0]
    assert cw.quotes[0].quote.replace("\\", "") in md.replace("\\", "")
    assert "verified:" in md
    assert actions_text(view).startswith(
        "Verdict: Already done. The closest work and the quotes are in the panel (tab Verdict). "
        "You can design the experiment"
    )
    assert "refine your idea (1 left), or stop." in actions_text(view)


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
    assert actions_text(view).endswith(REFINE_UNAVAILABLE)
    assert REFINE_UNAVAILABLE == "Refining is no longer available."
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


def test_button_labels() -> None:
    from gate1_model import BUTTON_DESIGN_ANYWAY, BUTTON_START

    assert (BUTTON_START, BUTTON_DESIGN_ANYWAY) == ("Start the search", "Design anyway")
    assert Gate1Action.CONTINUE.value == "continue"  # contract action unchanged


def test_gate_message_without_refinements_and_with_an_error() -> None:
    view = build_gate1_view(gate1_request(pivots_left=0))
    assert actions_text(view) == (
        "Your research plan is ready. It is shown in the panel on the right. "
        "Start the search with this plan or stop. Refining is no longer available."
    )
    a = already_done_assessment()
    done = actions_text(build_gate1_view(gate1_request(assessment=a, pivots_left=0)))
    assert done.endswith("as a replication or stop. Refining is no longer available.")
    err = actions_text(build_gate1_view(gate1_request(error="refine needs text")))
    assert err.startswith("**Error:** refine needs text\n\nYour research plan is ready.")
