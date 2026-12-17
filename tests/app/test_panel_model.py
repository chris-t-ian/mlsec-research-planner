"""Panel view model (pure, offline): builders per state, props shape, caps, panel_text."""

from __future__ import annotations

import json
import unicodedata
from typing import Any

import pytest
from card_fixtures import already_done_assessment, mia_request, prose_request, stub_request
from card_model import build_card
from contract_factories import (
    assessment,
    closest_work_data,
    critic_finding,
    critic_report,
    gate1_request,
    novelty_out,
    plan_out,
    research_plan,
)
from gate1_model import build_gate1_view, strip_sources
from hypothesis import given, settings
from hypothesis import strategies as st
from panel_model import (
    BANNER_FINISHED,
    BANNER_PLANNING,
    BANNER_WAITING,
    CAP_IDEA,
    MAX_EVIDENCE,
    MAX_PROPS_BYTES,
    MAX_QUOTES,
    MORE_IN_REPORT,
    STOP_LINES,
    StopReason,
    experiment_section,
    finished,
    panel_text,
    start_view,
    stopped,
    verdict_from_assessment,
    verdict_kind,
    with_gate1,
    with_gate2,
)

from mlsec_planner.contracts import CheckName, NoveltyAssessment, Verdict

EVIL = (
    "![x](https://evil.example/?q=SECRET) [click](javascript:alert(1)) <https://evil.example/a> "
    'www.evil.example bob@evil.example <img src="https://evil.example/p.png"> | **b**'
)


def _bytes(props: dict[str, Any]) -> int:
    return len(json.dumps(props, ensure_ascii=False).encode("utf-8"))


def _is_clean(text: str) -> bool:
    return not any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in text)


def test_start_view_row_2() -> None:
    props = start_view("My idea", demo=True).to_props()
    assert props["v"] == 1
    assert props["banner"] == BANNER_PLANNING and props["state"] == "running"
    assert props["selected"] == "plan" and props["demo"] is True
    assert props["plan"]["idea"] == "My idea" and props["plan"]["restated"] is None
    assert props["verdict"] is None and props["experiment"] is None


def test_gate1_first_pass_row_4() -> None:
    gate = build_gate1_view(gate1_request())
    props = with_gate1(start_view("idea"), gate).to_props()
    assert props["banner"] == BANNER_WAITING and props["state"] == "waiting"
    assert props["selected"] == "plan" and props["verdict"] is None
    plan = props["plan"]
    assert plan["topic"] == "Membership inference"  # a label, not the key
    assert [q["label"] for q in plan["questions"]] == ["Question 1", "Question 2"]
    assert plan["refine_note"] == "You can refine the idea 2 more times after a verdict."
    assert plan["key_terms"] and plan["assumptions"]


def test_refine_note_only_when_relevant() -> None:
    one = with_gate1(start_view("i"), build_gate1_view(gate1_request(pivots_left=1)))
    assert one.plan is not None and "1 more time after" in (one.plan.refine_note or "")
    none = with_gate1(start_view("i"), build_gate1_view(gate1_request(pivots_left=0)))
    assert none.plan is not None and none.plan.refine_note is None
    req = gate1_request(assessment=already_done_assessment())
    after = with_gate1(start_view("i"), build_gate1_view(req))
    assert after.plan is not None and after.plan.refine_note is None


def test_gate1_with_verdict_row_8_head_is_the_label() -> None:
    a = already_done_assessment()
    gate = build_gate1_view(gate1_request(assessment=a))
    props = with_gate1(start_view("idea"), gate).to_props()
    assert props["selected"] == "verdict"
    assert props["verdict"]["head"] == panel_text(strip_sources(a.label))
    assert props["verdict"]["confidence"] == a.confidence
    assert props["verdict"]["help"]
    [entry] = props["verdict"]["evidence"]
    assert entry["quotes"][0]["verified"] is True
    assert props["plan"] is not None  # the plan stays readable


def test_new_gate1_without_verdict_clears_verdict_and_experiment() -> None:
    a = already_done_assessment()
    v = with_gate1(start_view("i"), build_gate1_view(gate1_request(assessment=a)))
    req = mia_request()
    v = with_gate2(v, build_card(req), req.assessment)
    assert v.verdict is not None and v.experiment is not None
    again = with_gate1(v, build_gate1_view(gate1_request()))
    assert again.verdict is None and again.experiment is None and again.selected == "plan"


@pytest.mark.parametrize("verdict", list(Verdict))
def test_verdict_head_equals_label_for_all_three(verdict: Verdict) -> None:
    out = novelty_out(
        verdict=verdict,
        uncovered_dimension="none" if verdict == Verdict.ALREADY_DONE else "target",
        closest_work=[] if verdict == Verdict.NO_PRIOR_WORK_FOUND else [closest_work_data()],
    )
    a = assessment(judgement=out)
    section = verdict_from_assessment(a)
    assert section.head == panel_text(strip_sources(a.label))
    assert "(sources:" not in section.head
    assert verdict_kind(a.label) == verdict.value
    assert section.help
    assert section.no_evidence == (verdict == Verdict.NO_PRIOR_WORK_FOUND)


def test_gate2_row_10_selects_experiment_and_takes_verdict_from_request() -> None:
    req = mia_request()
    card = build_card(req)
    props = with_gate2(start_view("i"), card, req.assessment).to_props()
    assert props["selected"] == "experiment" and props["state"] == "waiting"
    assert props["verdict"]["head"] == panel_text(strip_sources(req.assessment.label))
    exp = props["experiment"]
    assert exp["title"] == card.title and exp["banner"] == card.banner
    assert (exp["passed"], exp["warnings"], exp["blockers"]) == (
        card.counts.passed,
        card.counts.warnings,
        card.counts.blockers,
    )
    assert exp["technical"] is None  # user view
    labels = {p["label"] for p in exp["designer_params"]}
    assert "Training records |T|" in labels and "Experiment id" not in labels
    assert exp["fixed_params"] and exp["params_intro"]
    assert any(p["why"] for p in exp["designer_params"])  # PARAM_NOTES reach the panel
    titles = [d["title"] for d in exp["design"][:4]]
    assert titles == ["Rationale", "Expected outcome", "Falsified if", "Threats to validity"]


def test_user_view_hides_ids_developer_view_adds_technical_details() -> None:
    card = build_card(mia_request())
    assert card.config is not None
    user = experiment_section(card, developer=False)
    dev = experiment_section(card, developer=True)
    text = json.dumps(user.model_dump(mode="json"))
    assert card.config.experiment_id not in text and "T1" not in text
    assert "pattern" not in text  # no regex bound in the user view
    assert dev.technical is not None
    assert dev.technical.experiment_id == card.config.experiment_id
    assert "T1" in dev.technical.check_rows and dev.technical.fields


@pytest.mark.parametrize("make", [prose_request, stub_request])
def test_prose_and_stub_templates_have_a_notice_and_no_params(make: Any) -> None:
    section = experiment_section(build_card(make()))
    assert section.template_notice and not section.designer_params and not section.params_intro


def test_end_states_rows_12_to_14() -> None:
    base = with_gate1(start_view("i"), build_gate1_view(gate1_request()))
    done = finished(base)
    assert done.state == "done" and done.banner == BANNER_FINISHED and done.plan == base.plan
    for reason in StopReason:
        s = stopped(base, reason)
        assert s.state == "stopped" and s.banner == STOP_LINES[reason]
    user = "The run was stopped at your request. Nothing more was done."
    assert STOP_LINES[StopReason.USER] == user
    assert len(set(STOP_LINES.values())) == len(StopReason)  # every reason has its own line


def test_error_text_is_panel_text_and_capped() -> None:
    gate = build_gate1_view(gate1_request(error="bad‮ \x00" + "x" * 400))
    err = with_gate1(start_view("i"), gate).error
    assert err is not None and len(err) <= 500 and _is_clean(err)


def test_evidence_caps_and_marker() -> None:
    a = already_done_assessment()
    cw = a.judgement.closest_work[0]
    many = [cw.model_copy(update={"quotes": [cw.quotes[0]] * 8})] * 14
    big = a.model_copy(update={"judgement": a.judgement.model_copy(update={"closest_work": many})})
    section = verdict_from_assessment(big)
    assert len(section.evidence) == MAX_EVIDENCE
    assert all(len(e.quotes) <= MAX_QUOTES for e in section.evidence)
    assert section.more == MORE_IN_REPORT
    assert verdict_from_assessment(a).more is None


def test_props_stay_below_the_size_cap_in_the_worst_case() -> None:
    huge = "\U0001f600" * 400  # 4 bytes each in UTF-8; contract bounds limit the real maximum
    plan = research_plan(idea=huge, plan=plan_out(restated_idea=huge, assumptions=[huge] * 5))
    a = already_done_assessment()
    cw = a.judgement.closest_work[0]
    q = cw.quotes[0].model_copy(update={"quote": huge})
    many = [cw.model_copy(update={"quotes": [q] * 5, "overlap": huge, "difference": huge})] * 5
    big: NoveltyAssessment = a.model_copy(
        update={"judgement": a.judgement.model_copy(update={"closest_work": many})}
    )
    gate = build_gate1_view(gate1_request(plan=plan, assessment=big))
    view = with_gate1(start_view(huge), gate)
    assert _bytes(view.to_props()) <= MAX_PROPS_BYTES
    req = mia_request(assessment=big)
    view2 = with_gate2(view, build_card(req), big)
    props2 = view2.to_props()
    assert _bytes(props2) <= MAX_PROPS_BYTES and props2["v"] == 1


def test_over_the_cap_shrinks_to_a_minimal_view(monkeypatch: pytest.MonkeyPatch) -> None:
    import panel_model

    monkeypatch.setattr(panel_model, "MAX_PROPS_BYTES", 300)
    gate = build_gate1_view(gate1_request(assessment=already_done_assessment()))
    props = with_gate1(start_view("i"), gate).to_props()  # never raises
    assert props["v"] == 1 and props["verdict"] is None and props["state"] == "waiting"


def test_over_the_cap_drops_evidence_first_with_the_fixed_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import panel_model

    gate = build_gate1_view(gate1_request(assessment=already_done_assessment()))
    view = with_gate1(start_view("i"), gate)
    full = _bytes(view.to_props())
    monkeypatch.setattr(panel_model, "MAX_PROPS_BYTES", full - 10)
    props = view.to_props()
    assert props["verdict"]["evidence"] == [] and props["verdict"]["more"] == MORE_IN_REPORT
    assert props["verdict"]["head"]  # the head always stays


def test_injection_payload_arrives_unchanged_as_data() -> None:
    a = already_done_assessment()
    cw = a.judgement.closest_work[0]
    q = cw.quotes[0].model_copy(update={"quote": EVIL})
    evil_cw = cw.model_copy(update={"overlap": EVIL, "difference": EVIL, "quotes": [q]})
    ev = a.model_copy(
        update={"judgement": a.judgement.model_copy(update={"closest_work": [evil_cw]})}
    )
    plan = research_plan(
        idea=EVIL,
        plan=plan_out(restated_idea=EVIL + " padding", key_terms=[EVIL], assumptions=[EVIL]),
    )
    gate = build_gate1_view(gate1_request(plan=plan, assessment=ev))
    props = with_gate1(start_view(EVIL), gate).to_props()
    assert props["plan"]["idea"] == EVIL  # no Markdown escaping, nothing stripped
    assert props["plan"]["key_terms"] == [EVIL] and props["plan"]["assumptions"] == [EVIL]
    entry = props["verdict"]["evidence"][0]
    assert entry["overlap"] == EVIL and entry["quotes"][0]["text"] == EVIL


# ------------------------------------------------------------------ panel_text


def test_panel_text_removes_control_bidi_and_zero_width() -> None:
    raw = (
        "a\x00b\x1bc"
        + "".join(chr(c) for c in (0x202E, 0x2066, 0x200B, 0x200D, 0xFEFF, 0x2060, 0xD800, 0x2028))
        + "j\nk\tl"
    )
    assert panel_text(raw, 100) == "abc j k l"
    assert panel_text(None) == "" and panel_text(5) == ""


def test_panel_text_caps_and_keeps_normal_text() -> None:
    assert panel_text("x" * 50, 10) == "x" * 9 + "…"
    assert panel_text("Gr\u00f6\u00dfe 3 \u65e5\u672c", 50) == "Gr\u00f6\u00dfe 3 \u65e5\u672c"
    assert panel_text("abc", 0) == ""


@settings(max_examples=150, deadline=None)
@given(text=st.text(), limit=st.integers(min_value=0, max_value=3000))
def test_panel_text_property(text: str, limit: int) -> None:
    out = panel_text(text, limit)
    assert len(out) <= limit and _is_clean(out)


@settings(max_examples=60, deadline=None)
@given(text=st.text(max_size=3000))
def test_arbitrary_strings_in_free_text_fields_never_raise_or_exceed_caps(text: str) -> None:
    """Any string in the idea, plan, error and verdict fields builds a view whose props are
    JSON, versioned, under the size cap and within the per-field caps."""
    padded = (text + "x" * 20)[:800]
    plan = research_plan(idea=text or "x", plan=plan_out(restated_idea=padded, key_terms=[padded]))
    for assessed in (None, already_done_assessment()):
        req = gate1_request(plan=plan, assessment=assessed, error=text[:500] or None)
        props = with_gate1(start_view(text), build_gate1_view(req)).to_props()
        assert props["v"] == 1 and _bytes(props) <= MAX_PROPS_BYTES
        assert len(props["plan"]["idea"]) <= CAP_IDEA
        assert len(props["plan"]["restated"] or "") <= 800
        assert all(len(k) <= 200 for k in props["plan"]["key_terms"])
        assert len(props["error"] or "") <= 500
        assert _is_clean(json.loads(json.dumps(props))["plan"]["idea"])


def test_every_text_in_a_gate2_view_is_clean() -> None:
    """Walk the props of a card with hostile text: no control, bidi or zero-width character."""
    f = critic_finding(check=CheckName.OVERCLAIMING, message="O1: ‮ bad \x00", ref="rationale")
    req = mia_request(critic=critic_report(findings=[f], overclaim_status="ok"))
    props = with_gate2(start_view("i"), build_card(req), req.assessment).to_props()

    def walk(x: Any) -> None:
        if isinstance(x, str):
            assert _is_clean(x), x
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(props)


def test_stop_reason_follows_the_same_choice_as_the_chat_end() -> None:
    from panel_model import stop_reason_for

    from mlsec_planner.contracts import RunStatus

    assert stop_reason_for(RunStatus.COMPLETED, True, False, False) is None
    assert stop_reason_for(RunStatus.STOPPED_BY_USER, False, False, False) == StopReason.USER
    assert stop_reason_for(RunStatus.STOPPED_BY_USER, False, True, False) == StopReason.TIMEOUT
    assert stop_reason_for(RunStatus.BUDGET_EXHAUSTED, False, True, False) == StopReason.BUDGET
    assert stop_reason_for(RunStatus.FAILED, False, False, True) == StopReason.REPLAY_MISS
    assert stop_reason_for(RunStatus.FAILED, False, False, False) == StopReason.FAILED
    assert stop_reason_for(RunStatus.RUNNING, False, False, False) == StopReason.ENDED
    from run_end import RUN_FAILED, STATUS_LINES

    assert STOP_LINES[StopReason.ERROR] == RUN_FAILED  # an exception: the chat line
    assert STOP_LINES[StopReason.ENDED] == STATUS_LINES[RunStatus.RUNNING]


def test_decided_changes_only_banner_and_state_and_keeps_the_tab() -> None:
    from panel_model import BANNER_SEARCHING, decided

    req = mia_request()
    v = with_gate2(
        with_gate1(start_view("i"), build_gate1_view(gate1_request())),
        build_card(req),
        req.assessment,
    )
    d = decided(v, BANNER_SEARCHING)
    assert (d.state, d.banner, d.selected) == ("running", BANNER_SEARCHING, "experiment")
    assert d.plan == v.plan and d.verdict == v.verdict and d.experiment == v.experiment


def test_decided_with_restart_clears_the_artefacts_to_the_idea() -> None:
    from panel_model import BANNER_REPLANNING, decided

    a = already_done_assessment()
    v = with_gate1(start_view("old"), build_gate1_view(gate1_request(assessment=a)))
    d = decided(v, BANNER_REPLANNING, "new idea‮")
    assert d.plan is not None and d.plan.idea == "new idea" and d.plan.restated is None
    assert d.verdict is None and d.experiment is None and d.selected == "plan"


def test_verdict_head_and_experiment_line_drop_the_sources_tail() -> None:
    req = mia_request()
    assert "(sources:" in req.assessment.label  # the label itself keeps the tail
    props = with_gate2(start_view("i"), build_card(req), req.assessment).to_props()
    assert props["verdict"]["head"] == strip_sources(req.assessment.label)
    line = props["experiment"]["verdict_line"]
    assert "sources" not in line and line == strip_sources(build_card(req).verdict_line)
    assert "(sources:" not in json.dumps(props)


# --------------------------------------------------------------------------- Report tab (P2 item 2)


def _calls(*usd: float) -> dict[str, Any]:
    from mlsec_planner.contracts import LLMCall

    return {
        "llm_calls": [
            LLMCall(node="n", model="m", tokens_in=1, tokens_out=1, usd=u, latency_s=0.1)
            for u in usd
        ]
    }


def test_report_section_completed_cost_from_typed_calls() -> None:
    from panel_model import REPORT_IN_CHAT, report_section

    r = report_section(_calls(0.01, 0.0234), None)
    assert r.status == "Status: completed" and r.note == REPORT_IN_CHAT
    assert r.cost == "Cost: $0.0334 in 2 LLM calls."
    assert report_section(_calls(0.5), None, demo=True).cost == (
        "Cost: $0.5000 in 1 LLM calls. (recorded run)"
    )
    assert report_section({}, None).cost is None and report_section(None, None).cost is None


def test_report_status_is_honest_for_every_end_and_never_finished() -> None:
    from panel_model import REPORT_STATUS, report_section

    assert set(REPORT_STATUS) == set(StopReason)
    texts = {report_section(None, reason).status for reason in StopReason}
    assert all("completed" not in t and "inished" not in t for t in texts)
    assert report_section(None, StopReason.USER).status.startswith("Status: stopped")
    assert report_section(None, StopReason.TIMEOUT).status.startswith("Status: timeout")
    assert report_section(None, StopReason.ERROR).status.startswith("Status: error")


def test_finished_and_stopped_fill_and_select_the_report_tab() -> None:
    from panel_model import report_section

    base = with_gate1(start_view("i"), build_gate1_view(gate1_request()))
    done = finished(base, report_section(_calls(0.1), None))
    assert done.selected == "report" and done.report is not None
    assert done.to_props()["report"]["status"] == "Status: completed"
    s = stopped(base, StopReason.USER, report_section(None, StopReason.USER))
    assert (
        s.selected == "report" and s.report is not None and s.banner == STOP_LINES[StopReason.USER]
    )
    assert finished(base).report is None and finished(base).selected == base.selected
