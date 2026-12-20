"""Experiment Card diagrams: numbers, layout, determinism, purity, injection."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
from card_diagram import THREAT_NOT_ACCESSIBLE, pipeline_spec, threat_spec
from card_figure import figure_from_spec
from card_fixtures import example_config, finding, mia_request, prose_request, stub_request
from card_markdown import card_markdown, cell
from card_model import build_card
from contract_factories import (
    assessment,
    critic_finding,
    critic_report,
    design,
    mia_config,
    quote,
)

from mlsec_planner.contracts import ADULT_N_RECORDS, CheckName, DesignOut, MIAGenLRAConfig

APP = Path(__file__).resolve().parents[2] / "app"


def _node(spec, node_id):
    return next(n for n in spec.nodes if n.id == node_id)


def test_numbers_equal_config() -> None:
    cfg = example_config()
    spec = pipeline_spec(build_card(mia_request()))
    assert spec is not None
    assert ADULT_N_RECORDS == 48_842
    assert f"{ADULT_N_RECORDS:,} records" in _node(spec, "dataset").lines
    assert _node(spec, "sample").lines[1] == f"T = {cfg.n_members:,}, R = {cfg.n_reference:,}"
    assert _node(spec, "fit").lines == (
        f"Fit {cfg.generator.upper()} on T",
        f"{cfg.generator_epochs:,} epochs",
    )
    assert _node(spec, "synthetic").lines[1] == f"S = {cfg.n_synthetic:,}"
    assert _node(spec, "eval").lines[1:] == (
        f"{cfg.n_target_members:,} members",
        f"{cfg.n_target_nonmembers:,} non-members",
    )
    assert _node(spec, "attack").lines[0] == f"Gen-LRA, k = {cfg.k}"
    assert _node(spec, "attack").lines[2] == ", ".join(cfg.baselines)
    assert _node(spec, "metrics").lines == (*cfg.metrics, "tpr_at_fpr_0 (secondary)")
    assert _node(spec, "runs").lines[1] == f"{len(cfg.seeds)} seeds x 1 generator = 5 runs"


@pytest.mark.parametrize(
    ("field", "value", "node", "idx", "expected"),
    [
        ("n_members", 1500, "sample", 1, "T = 1,500"),
        ("n_reference", 777, "sample", 1, "R = 777"),
        ("generator_epochs", 123, "fit", 1, "123 epochs"),
        ("n_synthetic", 1234, "synthetic", 1, "S = 1,234"),
        ("n_target_members", 500, "eval", 1, "500 members"),
        ("n_target_nonmembers", 1000, "eval", 2, "1,000 non-members"),
        ("k", 7, "attack", 0, "Gen-LRA, k = 7"),
    ],
)
def test_changed_field_reaches_diagram(field, value, node, idx, expected) -> None:
    cfg = mia_config(**{field: value})
    spec = pipeline_spec(build_card(mia_request(design=design(config=cfg, estimate=None))))
    assert expected in _node(spec, node).lines[idx]


def test_tags_follow_statuses() -> None:
    fs = [finding(CheckName.SAMPLE_SIZE, "N3"), finding(CheckName.BASELINE, "B1", "blocker")]
    card = build_card(mia_request(findings=fs))
    user = pipeline_spec(card)  # section 7: the user view names the check, not the row id
    assert _node(user, "synthetic").tag.text == "warn · sample size"
    assert _node(user, "attack").tag.text == "block · baselines"
    assert _node(user, "eval").tag.text == "pass · sample size"
    assert _node(user, "fit").tag.text == "pass · budget"
    spec = pipeline_spec(card, developer=True)  # developer view keeps the ids
    assert _node(spec, "synthetic").tag.text == "warn · N3"
    assert _node(spec, "attack").tag.text == "block · B1"
    assert _node(spec, "eval").tag.text == "pass · sample_size"
    assert _node(spec, "fit").tag.text == "pass · budget"
    assert _node(spec, "dataset").tag is None and _node(spec, "metrics").tag is None


def test_no_diagrams_for_stub_and_prose() -> None:
    for req in (stub_request(), prose_request()):
        card = build_card(req)
        assert pipeline_spec(card) is None
        assert threat_spec(card) is None


@pytest.mark.parametrize("which", ["pipeline", "threat"])
def test_layout_no_overlap_and_edges_on_borders(which) -> None:
    card = build_card(mia_request())
    spec = pipeline_spec(card) if which == "pipeline" else threat_spec(card)
    nodes = {n.id: n for n in spec.nodes}
    for a in spec.nodes:
        assert a.x >= 0 and a.x + a.w <= spec.width and a.y >= 0 and a.y + a.h <= spec.height
        for b in spec.nodes:
            if a.id < b.id:
                apart = a.x + a.w <= b.x or b.x + b.w <= a.x or a.y + a.h <= b.y or b.y + b.h <= a.y
                assert apart, (a.id, b.id)

    def on_border(n, x, y) -> bool:
        inside = n.x <= x <= n.x + n.w and n.y <= y <= n.y + n.h
        edge = x in (n.x, n.x + n.w) or y in (n.y, n.y + n.h)
        return inside and edge

    for e in spec.edges:
        assert on_border(nodes[e.src], e.x1, e.y1), e
        assert on_border(nodes[e.dst], e.x2, e.y2), e


def test_pipeline_edges_and_coordinates_as_specified() -> None:
    spec = pipeline_spec(build_card(mia_request()))
    assert [(e.src, e.dst, e.label) for e in spec.edges] == [
        ("dataset", "sample", None),
        ("sample", "fit", None),
        ("fit", "synthetic", None),
        ("sample", "eval", "T and H"),
        ("synthetic", "attack", "synthetic data only"),
        ("eval", "attack", "targets + R"),
        ("attack", "metrics", None),
    ]
    coords = {n.id: (n.x, n.y) for n in spec.nodes}
    assert coords["dataset"] == (0, 40) and coords["metrics"] == (960, 224)
    assert coords["runs"] == (960, 52)
    assert (spec.width, spec.height) == (1152, 352)


def test_threat_model_wording_is_spec_text() -> None:
    spec = threat_spec(build_card(mia_request()))
    assert [b.label for b in spec.bands] == ["Data holder", "Attacker, no-box: sees S and R only"]
    assert sorted(line for n in spec.nodes for line in n.lines) == sorted(
        ["Training data T", "Generator", "Synthetic S", "Reference R", "Membership score"]
    )
    assert [(e.src, e.dst, e.label) for e in spec.edges] == [
        ("train", "generator", None),
        ("generator", "synthetic", "released"),
        ("synthetic", "score", None),
        ("reference", "score", None),
    ]
    assert spec.labels[0].text == THREAT_NOT_ACCESSIBLE
    assert THREAT_NOT_ACCESSIBLE == (
        "Not accessible to the attacker: training records, model weights, queries to the generator."
    )


def test_determinism() -> None:
    a, b = build_card(mia_request()), build_card(mia_request())
    for fn in (pipeline_spec, threat_spec):
        assert fn(a).model_dump_json() == fn(b).model_dump_json()
        assert figure_from_spec(fn(a)).to_json() == figure_from_spec(fn(b)).to_json()


HOSTILE = "**bold** [x](http://evil.example) <script>alert(1)</script> <img src=x onerror=1> `c`"


def _hostile_request():
    d_out = DesignOut(
        rationale=HOSTILE,
        expected_outcome=HOSTILE,
        falsified_if=HOSTILE + " ten chars",
        threats_to_validity=[HOSTILE],
    )
    cfg = MIAGenLRAConfig.model_validate(
        example_config().model_dump() | {"hypothesis": HOSTILE + " padded text"}
    )
    llm = critic_finding(
        check=CheckName.OVERCLAIMING, origin="llm", message="O3: " + HOSTILE, ref=HOSTILE[:100]
    )
    return mia_request(
        design=design(design=d_out, config=cfg, estimate=None),
        critic=critic_report(findings=[llm], overclaim_status="ok"),
        error=HOSTILE,
    )


def test_injection_is_literal_text_and_never_in_diagrams() -> None:
    card = build_card(_hostile_request())
    md = card_markdown(card)
    assert not re.search(r"(?<!\\)[<>]", md)  # every angle bracket is escaped
    assert "\\<script\\>" in md
    assert not re.search(r"(?<!\\)\]\(", md)  # brackets are escaped, so no link forms
    assert "http://evil" not in md  # autolink is broken up
    for spec in (pipeline_spec(card), threat_spec(card)):
        dumped = spec.model_dump_json()
        fig = figure_from_spec(spec).to_json()
        for needle in ("script", "evil", "bold", "padded text", "onerror"):
            assert needle not in dumped
            assert needle not in fig


def _live_pipes(text: str) -> int:
    """Pipes not escaped by an odd run of backslashes."""
    return len([m for m in re.finditer(r"(\\*)\|", text) if len(m.group(1)) % 2 == 0])


@pytest.mark.parametrize("text", ["|lead", "mid|dle", "a\\|b", "\\\\|x", "|", "a||b"])
def test_table_cells_have_no_live_pipe(text) -> None:
    assert _live_pipes(cell(text)) == 0


def test_hostile_hypothesis_with_leading_pipe_keeps_columns() -> None:
    from card_markdown import params_block

    cfg = MIAGenLRAConfig.model_validate(
        example_config().model_dump() | {"hypothesis": "| injected | column | here ok"}
    )
    card = build_card(mia_request(design=design(config=cfg, estimate=None)))
    # the hypothesis is the lead in the user view; its table row is in the technical block
    from card_markdown import technical_block

    row = next(r for r in technical_block(card).splitlines() if r.startswith("| hypothesis"))
    assert _live_pipes(row[1:-1]) == 3  # four columns
    for line in params_block(card).splitlines():
        if line.startswith("| ") and not line.startswith(("| Parameter", "| ---")):
            assert "injected" not in line


def test_markdown_has_banner_and_blocks() -> None:
    md = card_markdown(build_card(mia_request()))
    for needle in (
        "Plan only. Template is not runnable, nothing was executed.",
        "### Critic checks",
        "### Parameters",
        "### Design",
        "### Evidence for the verdict",
        "not estimated",
    ):
        assert needle in md


def test_failed_quote_is_struck_through() -> None:
    md = card_markdown(build_card(mia_request(assessment=assessment(failed_quotes=[quote()]))))
    assert "not found in source" in md and "~~" in md


@pytest.mark.parametrize(
    "module",
    [
        "card_model.py",
        "card_diagram.py",
        "card_markdown.py",
        "gate1_model.py",
        "run_end.py",
        "planner_run.py",
        "progress_model.py",
    ],
)
def test_pure_modules_import_no_chainlit_or_plotly(module) -> None:
    tree = ast.parse((APP / module).read_text())
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    assert not roots & {
        "chainlit",
        "plotly",
        "card_figure",
        "card_render",
        "gate1_render",
        "planner_chat",
        "progress_render",
    }


def test_figure_json_is_valid() -> None:
    fig = figure_from_spec(pipeline_spec(build_card(mia_request())))
    assert json.loads(fig.to_json())["layout"]["width"] == 1152


def test_user_view_has_groups_intro_and_no_ids_or_regex() -> None:
    from card_markdown import PARAM_INTRO, technical_block

    card = build_card(mia_request())
    md = card_markdown(card)
    assert PARAM_INTRO in md
    assert "**Chosen by the designer**" in md and "**Fixed by the template**" in md
    assert "| Parameter | Value | Allowed range | Why this range | Check |" in md
    assert "Training records" in md
    assert "Technical details" not in md and "experiment\\_id" not in md
    assert "pattern" not in md and "T1" not in md and "mia-tvae-cpu" not in md
    assert "|T|, generator training set" in md.replace("\\|", "|")
    dev = card_markdown(card, developer=True)
    assert "### Technical details" in dev and "mia-tvae-cpu" in dev
    assert "T1" in dev and "pattern" in dev and "experiment\\_id" in dev
    assert technical_block(card) in dev
