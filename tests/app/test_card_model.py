"""Experiment Card view model: check statuses, header, cases, parameter table, actions."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from card_fixtures import (
    already_done_assessment,
    estimate,
    example_config,
    finding,
    mia_request,
    prose_request,
    stub_request,
)
from card_model import (
    BANNER_NOT_EXECUTED,
    BANNER_PLAN_ONLY,
    BANNER_PROSE,
    PARAM_NOTES,
    ROWS,
    ActionKind,
    build_card,
    decision_for,
)
from contract_factories import assessment, critic_finding, critic_report, design, quote
from pydantic import ValidationError

from mlsec_planner.contracts import CheckName, MIAGenLRAConfig

DOC = Path(__file__).resolve().parents[2] / "docs" / "critic-checks.md"
_ID_TO_CHECK = {
    "Q": CheckName.QUOTE_MATCH,
    "B": CheckName.BASELINE,
    "S": CheckName.SEEDS,
    "N": CheckName.SAMPLE_SIZE,
    "C": CheckName.BUDGET,
    "T": CheckName.TEMPLATE_RUNNABLE,
    "O": CheckName.OVERCLAIMING,
}


def _row(card, key):
    return next(r for r in card.checks if r.key == key)


def test_applicability_table_pins_critic_checks_doc() -> None:
    doc_ids = set(re.findall(r"^\| ([A-Z]\d) \|", DOC.read_text(), flags=re.M))
    in_table = {rid for rows in ROWS.values() for ids in rows.values() for rid in ids}
    assert doc_ids == in_table, "docs/critic-checks.md changed: update card_model.ROWS"
    for template, rows in ROWS.items():
        for check, ids in rows.items():
            assert all(_ID_TO_CHECK[i[0]] is check for i in ids), (template, check)


def test_mia_fixture_banner_and_t1_warning() -> None:
    card = build_card(mia_request())
    assert card.banner == BANNER_PLAN_ONLY
    assert _row(card, "template_runnable").status == "warning"
    assert card.title == "Gen-LRA membership inference on TVAE synthetic data (Adult)"
    assert card.run_grid == "5 seeds x 1 generator = 5 runs"
    assert card.counts.warnings == 1 and card.counts.blockers == 0
    assert card.compute is not None and not card.compute.estimated


def test_runnable_template_banner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(MIAGenLRAConfig, "RUNNABLE", True)
    assert build_card(mia_request(findings=[])).banner == BANNER_NOT_EXECUTED


@pytest.mark.parametrize(
    ("template", "check", "row_id"),
    [
        (t, c, r)
        for t, rows in ROWS.items()
        for c, ids in rows.items()
        for r in ids
        if t == "mia_gen_lra" and c is not CheckName.OVERCLAIMING
    ],
)
@pytest.mark.parametrize("severity", ["warning", "blocker"])
def test_status_per_row(template, check, row_id, severity) -> None:
    card = build_card(mia_request(findings=[finding(check, row_id, severity)]))
    assert _row(card, check.value).status == severity
    assert card.row_status[row_id] == severity
    others = [r for r in card.checks if r.key != check.value and r.key != "overclaiming_llm"]
    assert all(r.status in {"pass", "not_applicable"} for r in others)


def test_worst_severity_wins() -> None:
    fs = [finding(CheckName.BASELINE, "B2"), finding(CheckName.BASELINE, "B1", "blocker")]
    card = build_card(mia_request(findings=fs))
    assert _row(card, "baseline").status == "blocker"
    assert card.counts.blockers == 1 and card.counts.warnings == 1


def test_no_finding_is_pass() -> None:
    card = build_card(mia_request(findings=[]))
    assert _row(card, "baseline").status == "pass"
    assert card.counts.passed == len([r for r in card.checks if r.status == "pass"])


@pytest.mark.parametrize("status", ["ok", "failed", "skipped_budget", "disabled"])
def test_overclaim_llm_part_never_passes_when_not_run(status: str) -> None:
    card = build_card(
        mia_request(findings=[], critic=critic_report(findings=[], overclaim_status=status))
    )
    row = _row(card, "overclaiming_llm")
    if status == "ok":
        assert row.status == "pass" and row.detail is None
    else:
        assert row.status == "not_run" and row.detail == f"not run: {status}"
    assert _row(card, "overclaiming_det").status == "pass"
    not_counted = sum(1 for r in card.checks if r.status == "pass")
    assert card.counts.passed == not_counted


def test_overclaim_llm_finding_and_det_split() -> None:
    fs = [
        finding(CheckName.OVERCLAIMING, "O1", "blocker", ref="rationale"),
        critic_finding(
            check=CheckName.OVERCLAIMING,
            origin="llm",
            message="O3: claim too strong",
            ref="claim",
        ),
    ]
    card = build_card(mia_request(critic=critic_report(findings=fs, overclaim_status="ok")))
    assert _row(card, "overclaiming_det").status == "blocker"
    assert _row(card, "overclaiming_llm").status == "warning"


def test_finding_without_row_id_is_kept() -> None:
    f = critic_finding(check=CheckName.SEEDS, message="no id in this message")
    card = build_card(mia_request(findings=[f]))
    assert any(v.row_id is None and v.message == "no id in this message" for v in card.findings)
    assert _row(card, "seeds").status == "warning"
    assert card.counts.warnings == 1


def test_prose_only_card() -> None:
    card = build_card(prose_request())
    assert card.banner == BANNER_PROSE
    assert card.title == "Experiment design (no template)"
    assert card.lead is None and card.params == () and card.compute is None
    assert card.template_notice is not None
    for key in ("baseline", "seeds", "sample_size", "budget"):
        assert _row(card, key).status == "not_applicable"
    assert card.checks and _row(card, "template_runnable").row_ids == ("T2",)
    assert card.breadcrumb == "Experiment plan"
    assert card.technical_breadcrumb.startswith("prose-only")


def test_stub_template_has_notice_and_no_table() -> None:
    card = build_card(stub_request())
    assert card.template_notice and card.params == ()
    assert card.banner == BANNER_PLAN_ONLY
    assert _row(card, "baseline").status == "not_applicable"
    assert _row(card, "template_runnable").status == "warning"


def test_estimate_none_shows_not_estimated() -> None:
    card = build_card(mia_request())
    assert card.compute is not None and not card.compute.estimated
    assert card.compute.cpu_hours is None


def test_nonrunnable_estimate_shows_basis_not_hours() -> None:
    req = mia_request(design=design(config=example_config(), estimate=estimate(basis="my basis")))
    comp = build_card(req).compute
    assert comp is not None and not comp.estimated and comp.cpu_hours is None
    assert comp.basis == "my basis"


def test_error_and_already_done_and_unverified() -> None:
    card = build_card(mia_request(error="decision rejected: feedback"))
    assert card.error == "decision rejected: feedback"
    assert not card.design_anyway
    done = build_card(mia_request(assessment=already_done_assessment()))
    assert done.design_anyway
    unv = build_card(mia_request(assessment=assessment(failed_quotes=[quote()])))
    assert "UNVERIFIED" in unv.verdict_line
    assert all(not q.verified for e in unv.evidence for q in e.quotes)


def test_quote_blockers_shown_under_verdict() -> None:
    f = critic_finding(
        check=CheckName.QUOTE_MATCH,
        severity="blocker",
        target="assessment",
        message="Q2: verdict is UNVERIFIED",
    )
    card = build_card(mia_request(findings=[f]))
    assert [q.row_id for q in card.quote_blockers] == ["Q2"]


def test_verified_quote_marking() -> None:
    card = build_card(mia_request())
    assert card.evidence and all(q.verified for q in card.evidence[0].quotes)


@pytest.mark.parametrize("name", list(MIAGenLRAConfig.model_fields))
def test_param_table_matches_config(name: str) -> None:
    cfg = example_config()
    card = build_card(mia_request())
    row = next(p for p in card.params if p.name == name)
    value = getattr(cfg, name)
    expected = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
    assert row.value == expected
    fixed = name in MIAGenLRAConfig.FIXED_FIELDS
    assert (row.set_by == "code") == fixed


def test_param_table_has_one_row_per_field_in_order() -> None:
    card = build_card(mia_request())
    assert [p.name for p in card.params] == list(MIAGenLRAConfig.model_fields)


def test_schema_bounds_from_metadata() -> None:
    rows = {p.name: p for p in build_card(mia_request()).params}
    assert rows["n_members"].bound == "250 to 40,000"
    assert rows["generator"].bound == "one of tvae, ctgan"
    assert rows["seeds"].bound == "length 3 to 20"
    assert "one of dcr, dcr_diff, domias" in rows["baselines"].bound


def test_param_notes_are_the_contract_comments() -> None:
    src = (Path(__file__).resolve().parents[2] / "src/mlsec_planner/contracts.py").read_text()
    notes = PARAM_NOTES["mia_gen_lra"]
    for field, text in notes.items():
        line = next(ln for ln in src.splitlines() if re.match(rf"\s+{field}: ", ln))
        assert line.split("  # ", 1)[1] == text
    rows = {p.name: p for p in build_card(mia_request()).params}
    assert rows["generator_epochs"].rationale == ""
    assert rows["k"].rationale == notes["k"]


def test_param_check_column() -> None:
    f = finding(CheckName.SAMPLE_SIZE, "N3")
    rows = {p.name: p for p in build_card(mia_request(findings=[f])).params}
    assert rows["n_synthetic"].check == "warn · N3"
    assert rows["n_target_members"].check == "pass · sample_size"


def test_actions_and_revisions_left() -> None:
    card = build_card(mia_request())
    assert card.actions == (ActionKind.APPROVE, ActionKind.REVISE, ActionKind.STOP)
    none_left = build_card(mia_request(revisions_left=0))
    assert ActionKind.REVISE not in none_left.actions


def test_decisions() -> None:
    assert decision_for("approve", None, 2).action == "approve"
    assert decision_for("stop", "ignored", 2).feedback is None
    d = decision_for("revise", " more seeds ", 1)
    assert d.action == "revise" and d.feedback == "more seeds"
    with pytest.raises(ValidationError):
        decision_for("revise", "  ", 2)
    with pytest.raises(ValueError, match="no revisions"):
        decision_for("revise", "x", 0)


def _request_for(template: str):
    from contract_factories import backdoor_config, gate2_request, sae_config

    if template == "sae_feature_suppression":
        d = design(
            topic="interpretability_robustness",
            template=template,
            config=sae_config(),
            estimate=None,
        )
    else:
        d = design(
            topic="backdoors_hidden_objectives",
            template=template,
            config=backdoor_config(),
            estimate=None,
        )
    return lambda findings: gate2_request(design=d, critic=critic_report(findings=findings))


@pytest.mark.parametrize("severity", ["warning", "blocker"])
@pytest.mark.parametrize(
    ("template", "check", "row_id"),
    [
        (t, c, r)
        for t, rows in ROWS.items()
        if t in {"sae_feature_suppression", "backdoor_poisoning"}
        for c, ids in rows.items()
        if c is not CheckName.OVERCLAIMING
        for r in ids
    ],
)
def test_status_per_row_other_templates(template, check, row_id, severity) -> None:
    card = build_card(_request_for(template)([finding(check, row_id, severity)]))
    assert _row(card, check.value).status == severity
    assert card.row_status[row_id] == severity


def test_prose_only_rows() -> None:
    for check, rid in ((CheckName.TEMPLATE_RUNNABLE, "T2"), (CheckName.QUOTE_MATCH, "Q1")):
        base = prose_request()
        req = base.model_copy(update={"critic": critic_report(findings=[finding(check, rid)])})
        card = build_card(req)
        assert _row(card, check.value).status == "warning"


def test_not_run_is_never_pass() -> None:
    card = build_card(
        mia_request(findings=[], critic=critic_report(findings=[], overclaim_status="failed"))
    )
    assert card.check_status["overclaiming"] == "not_run"
    warn = build_card(
        mia_request(
            critic=critic_report(
                findings=[finding(CheckName.OVERCLAIMING, "O1")], overclaim_status="failed"
            )
        )
    )
    assert warn.check_status["overclaiming"] == "warning"


def test_c1_only_on_compute_row_and_n_members_has_n3() -> None:
    c1 = finding(CheckName.BUDGET, "C1")
    card = build_card(mia_request(findings=[c1]))
    rows = {p.name: p for p in card.params}
    assert rows["n_members"].check == "pass · budget, sample_size"
    assert rows["generator_epochs"].check == "pass · budget"
    assert card.compute.check == "warn · C1"
    n3 = build_card(mia_request(findings=[finding(CheckName.SAMPLE_SIZE, "N3")]))
    assert {p.name: p for p in n3.params}["n_members"].check == "warn · N3"
    c2 = build_card(mia_request(findings=[finding(CheckName.BUDGET, "C2", "blocker")]))
    assert {p.name: p for p in c2.params}["generator_epochs"].check == "block · C2"


def test_revise_unavailable_note() -> None:
    none_left = build_card(mia_request(revisions_left=0))
    assert none_left.revise_note == "Sending it back to the designer is no longer possible."
    assert build_card(mia_request()).revise_note is None


def test_title_from_typed_values_and_stub_label() -> None:
    from card_model import card_title

    assert (
        card_title(example_config())
        == "Gen-LRA membership inference on TVAE synthetic data (Adult)"
    )
    ctgan = MIAGenLRAConfig.model_validate(example_config().model_dump() | {"generator": "ctgan"})
    assert "CTGAN synthetic data" in card_title(ctgan)
    assert build_card(stub_request()).title == "Backdoor poisoning"


def test_breadcrumb_shows_revision_only_after_a_revision() -> None:
    from card_model import breadcrumb_text

    assert build_card(mia_request()).breadcrumb == "Experiment plan"
    assert breadcrumb_text(1, 1) == "Experiment plan · Revision 1 of 2"
    assert "pivot" not in build_card(mia_request()).breadcrumb


def test_param_groups_labels_and_ranges() -> None:
    card = build_card(mia_request())
    rows = {p.name: p for p in card.params}
    assert {n for n, p in rows.items() if p.group == "meta"} == {"experiment_id", "hypothesis"}
    assert {n for n, p in rows.items() if p.group == "fixed"} == {"template", "dataset", "attack"}
    assert rows["n_members"].label == "Training records |T|"
    assert rows["n_members"].range_text == "250 to 40,000"
    assert rows["generator"].range_text == "one of: tvae, ctgan"
    assert rows["seeds"].range_text == "3 to 20 values"
    assert rows["baselines"].range_text.startswith("at least 1 value; each one of: dcr")
    assert all("pattern" not in p.range_text and "^" not in p.range_text for p in card.params)
    assert rows["n_synthetic"].check_plain == "pass · sample size"


def test_unknown_field_label_and_plain_check_tag() -> None:
    from card_model import humanize

    assert humanize("some_new_field") == "Some new field"
    f = finding(CheckName.SAMPLE_SIZE, "N3", ref="n_synthetic")
    rows = {p.name: p for p in build_card(mia_request(findings=[f])).params}
    assert rows["n_synthetic"].check_plain == "warn · sample size"
    assert "N3" not in rows["n_synthetic"].check_plain


def test_gate2_text_counts_and_revisions() -> None:
    from card_markdown import actions_text

    two = actions_text(build_card(mia_request()))
    assert two.startswith("The experiment plan is ready for your review (tab Experiment): ")
    assert "checks passed, 1 warning, 0 blockers. Nothing was executed." in two
    assert two.endswith("You can send it back to the designer 2 more times.")
    one = actions_text(build_card(mia_request(revisions_left=1)))
    assert one.endswith("1 more time.")
    none = actions_text(build_card(mia_request(revisions_left=0)))
    assert none.endswith("Sending it back to the designer is no longer possible.")
    assert "Revisions left" not in two


def test_no_check_row_id_in_user_view_markdown_or_panel_props() -> None:
    """Check ids (C1, T1, N3, O2 ...) are developer details: not in the user text copy and not
    in the panel props (mia and stub fixtures); the developer view still has them."""
    import json
    import re

    from card_fixtures import stub_request
    from card_markdown import card_markdown
    from panel_model import experiment_section

    row_id = re.compile(r"\b[CTO]\d{1,2}\b|\b[A-Z]\d\b")
    for make in (mia_request, stub_request):
        card = build_card(make())
        md = card_markdown(card, developer=False)
        props = json.dumps(experiment_section(card, developer=False).model_dump(mode="json"))
        assert not row_id.search(md), row_id.search(md)
        assert not row_id.search(props), row_id.search(props)
    from card_fixtures import finding, t1_finding

    from mlsec_planner.contracts import CheckName

    card = build_card(mia_request([t1_finding(), finding(CheckName.BUDGET, "C1")]))
    assert "warn · C1" in card_markdown(card, developer=True)
    user = card_markdown(card, developer=False)
    assert "| compute | not estimated" in user and "warn · budget |" in user
    assert not row_id.search(user)
    from card_diagram import pipeline_spec

    spec = pipeline_spec(card)  # the mia card with a C1 finding
    tags = [n.tag.text for n in spec.nodes if n.tag]
    assert tags and not row_id.search(" ".join(tags)), tags
    assert pipeline_spec(build_card(stub_request())) is None  # a stub has no diagram


@pytest.mark.parametrize(
    ("n", "word", "text"),
    [(0, "warning", "0 warnings"), (1, "warning", "1 warning"), (2, "warning", "2 warnings"),
     (0, "blocker", "0 blockers"), (1, "blocker", "1 blocker"), (2, "check", "2 checks")],
)  # fmt: skip
def test_plural(n: int, word: str, text: str) -> None:
    from card_model import plural

    assert plural(n, word) == text


@pytest.mark.parametrize(
    ("n", "text"), [(1, "1 more time"), (2, "2 more times"), (0, "0 more times")]
)
def test_times(n: int, text: str) -> None:
    from card_model import times

    assert times(n) == text


@pytest.mark.parametrize("warnings", [0, 1, 2])
def test_counts_wording_in_gate2_text_card_header_and_panel(warnings: int) -> None:
    from card_markdown import actions_text, card_markdown
    from panel_model import start_view, with_gate2

    req = mia_request()
    card = build_card(req)
    card = card.model_copy(
        update={"counts": card.counts.model_copy(update={"warnings": warnings, "blockers": 1})}
    )
    word = "warning" if warnings == 1 else "warnings"
    assert f"{warnings} {word}, 1 blocker." in actions_text(card)
    assert f"· {warnings} {word} · 1 blocker" in card_markdown(card)
    props = with_gate2(start_view("i"), card, req.assessment).to_props()
    assert props["experiment"]["count_labels"][1:] == [f"{warnings} {word}", "1 blocker"]


def test_card_markdown_verdict_line_has_no_sources_tail() -> None:
    from card_markdown import card_markdown

    request = mia_request()
    assert "(sources:" in request.assessment.label
    md = card_markdown(build_card(request))
    assert "Verdict:" in md and "(sources:" not in md
