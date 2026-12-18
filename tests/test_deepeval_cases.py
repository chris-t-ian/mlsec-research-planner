"""benchmark/deepeval_cases.py: pure case building from a fixture state (no run dir, no
deepeval, no network)."""

from __future__ import annotations

import ast
from pathlib import Path

import contract_factories as f
import pytest

from mlsec_planner.benchmark import deepeval_cases as dc
from mlsec_planner.benchmark.novelty import BenchmarkItem
from mlsec_planner.contracts import Source, Verdict

IDEA = "Does Gen-LRA work against TVAE trained on Adult?"


def _item(**over: object) -> BenchmarkItem:
    data: dict[str, object] = {
        "id": "dev-01",
        "idea": IDEA,
        "expected_verdict": Verdict.PARTIALLY_DONE,
        "acceptable_verdicts": [Verdict.PARTIALLY_DONE],
        "expected_ids": [f.PAPER_A],
        "neighbor_ids": [],
        "expected_topic": "membership_inference",
        "why": "Paper A runs the attack;\n  TVAE is not evaluated.",
    }
    return BenchmarkItem.model_validate(data | over)


def _state(**over: object) -> dict:
    return f.planner_state(report=f.research_report(), **over)


def _ref(outcome: str = "ok") -> dc.RunRef:
    return dc.RunRef(item_id="dev-01", repeat=2, outcome=outcome)


def test_module_never_imports_deepeval() -> None:
    tree = ast.parse(Path(dc.__file__).read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    assert names and not [n for n in names if n.split(".")[0] == "deepeval"]


def test_faithfulness_case_uses_claim_section_and_judge_passages() -> None:
    rc = dc.build_run_cases(_ref(), _state(), _item())
    case = rc.cases[dc.FAITHFULNESS]
    assert case.input == IDEA
    assert case.retrieval_context == [
        f"[{f.PASSAGE_A}] {f.TEXT_A}",
        f"[{f.PASSAGE_B}] {f.TEXT_B}",
    ]
    out = case.actual_output or ""
    assert out.startswith("## Verdict")
    for heading in ("## Closest work", "## Gaps"):
        assert heading in out
    # claims only: no idea, plan, design, critic, cost or failed-sources section
    for heading in ("## Idea", "## Final plan", "## Design", "## Critic", "## Cost", "## Failed"):
        assert heading not in out
    assert "The attack exists; the generator differs." in out
    assert f.QUOTE_A in out
    assert "\\" not in out and "\u2060" not in out  # Markdown escapes removed
    assert "local_kb" in out  # was "local\_kb" in the rendered report


def test_contextual_precision_expected_output_from_labels_only() -> None:
    rc = dc.build_run_cases(_ref(), _state(), _item())
    case = rc.cases[dc.CONTEXTUAL_PRECISION]
    assert case.actual_output is None
    assert case.expected_output == (
        f"Verdict: partially done. Closest prior work: {f.PAPER_A}. "
        "Why: Paper A runs the attack; TVAE is not evaluated."
    )
    assert case.retrieval_context == rc.cases[dc.FAITHFULNESS].retrieval_context


def test_contextual_precision_not_applicable_without_expected_ids_or_label() -> None:
    no_ids = dc.build_run_cases(
        _ref(),
        _state(),
        _item(
            expected_ids=[],
            expected_verdict=Verdict.NO_PRIOR_WORK_FOUND,
            acceptable_verdicts=[Verdict.NO_PRIOR_WORK_FOUND],
        ),
    )
    assert dc.CONTEXTUAL_PRECISION not in no_ids.cases
    assert no_ids.not_applicable[dc.CONTEXTUAL_PRECISION] == "item has no expected paper ids"
    assert dc.FAITHFULNESS in no_ids.cases
    no_label = dc.build_run_cases(_ref(), _state(), None)
    assert no_label.not_applicable == {dc.CONTEXTUAL_PRECISION: "no benchmark label for this item"}


@pytest.mark.parametrize(
    ("state_over", "reason"),
    [
        ({"report": None}, "no report"),
        ({"report": f.research_report(assessment=None)}, "no assessment in the report"),
    ],
)
def test_faithfulness_not_applicable(state_over: dict, reason: str) -> None:
    rc = dc.build_run_cases(_ref(), f.planner_state(**state_over), _item())
    assert rc.not_applicable[dc.FAITHFULNESS] == reason
    assert dc.CONTEXTUAL_PRECISION in rc.cases


def test_no_judge_context_no_cases() -> None:
    rc = dc.build_run_cases(_ref(), _state(judge_context=None), _item())
    assert rc.cases == {}
    assert set(rc.not_applicable.values()) == {"no judge context"}


@pytest.mark.parametrize("outcome", ["failed", "skipped"])
def test_failed_or_skipped_run_has_no_cases(outcome: str) -> None:
    rc = dc.build_run_cases(_ref(outcome), _state(), _item())
    assert rc.cases == {}
    assert rc.not_applicable == dict.fromkeys(dc.METRICS, f"run {outcome}")
    assert rc.run_id is None


def test_tools_called_from_findings() -> None:
    findings = [
        f.findings(),
        f.findings(
            sub_question_id="q2",
            queries_run=[(Source.ARXIV, "gen-lra tvae"), (Source.OPENALEX, "dcr attack")],
        ),
    ]
    rc = dc.build_run_cases(_ref(), _state(findings=findings), _item())
    assert [(t.name, t.query) for t in rc.tools_called] == [
        ("local_kb", "membership inference synthetic data"),
        ("arxiv", "gen-lra tvae"),
        ("openalex", "dcr attack"),
    ]
    assert rc.run_id == "run-1"


def test_claim_section_none_without_verdict_heading() -> None:
    assert dc.claim_section("# Title\n\n## Idea\n\ntext\n") is None


def test_unescape_markdown() -> None:
    assert (
        dc.unescape_markdown("a\\_b \\[x\\] \\*y\\* https\\://\u2060z") == "a_b [x] *y* https://z"
    )


def test_idea_matches_folds_whitespace_and_case() -> None:
    assert dc.idea_matches(_item(), "  does GEN-LRA work against\nTVAE trained on Adult?")
    assert not dc.idea_matches(_item(), "another idea")
    assert not dc.idea_matches(_item(), None)


def test_unknown_metric_rejected() -> None:
    with pytest.raises(ValueError, match="unknown metrics"):
        dc.build_run_cases(_ref(), _state(), _item(), metrics=["g_eval"])


def test_core_faithfulness_case_grades_reasoning_and_overlaps_against_cited_papers() -> None:
    rc = dc.build_run_cases(_ref(), _state(), _item(), faithfulness_case="core")
    case = rc.cases[dc.FAITHFULNESS]
    title_a = f"Test paper {f.PAPER_A}"
    assert case.actual_output == (
        "The attack exists; the generator differs.\n\n"
        f'Paper {f.PAPER_A} ("{title_a}"): Same attack on the same data type.\n'
    )
    # only the cited paper's passages, labelled with paper id, title and passage id
    assert case.retrieval_context == [
        f'Paper {f.PAPER_A} ("{title_a}"), passage {f.PASSAGE_A}: {f.TEXT_A}'
    ]
    out = case.actual_output or ""
    # not graded: verdict label, confidence, sources, quotes, difference, gaps
    for absent in (
        "Verdict",
        "Confidence",
        "local_kb",
        f.QUOTE_A,
        "Does not evaluate TVAE",
        "TVAE not evaluated",
    ):
        assert absent not in out
    # contextual precision is unchanged by the faithfulness case
    report_rc = dc.build_run_cases(_ref(), _state(), _item())
    assert rc.cases[dc.CONTEXTUAL_PRECISION] == report_rc.cases[dc.CONTEXTUAL_PRECISION]


def test_core_faithfulness_not_applicable_without_closest_work() -> None:
    report = f.research_report(
        assessment=f.assessment(
            judgement=f.novelty_out(
                verdict=Verdict.NO_PRIOR_WORK_FOUND, closest_work=[], uncovered_dimension="none"
            )
        )
    )
    rc = dc.build_run_cases(
        _ref(), f.planner_state(report=report), _item(), faithfulness_case="core"
    )
    assert rc.not_applicable[dc.FAITHFULNESS] == "no closest work cited"


def test_unknown_faithfulness_case_rejected() -> None:
    with pytest.raises(ValueError, match="unknown faithfulness case"):
        dc.build_run_cases(_ref(), _state(), _item(), faithfulness_case="full")
