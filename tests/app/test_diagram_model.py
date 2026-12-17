"""SVG diagram view model (pure, offline): same nodes, edges, tags and labels as DiagramSpec
(AC15), caps, cleaning, arrowheads, determinism, props through the panel."""

from __future__ import annotations

import json
import re

import pytest
from card_diagram import DiagramSpec, Edge, Node, pipeline_spec, threat_spec
from card_fixtures import finding, mia_request, prose_request, stub_request
from card_model import build_card
from contract_factories import design, mia_config
from diagram_model import (
    CAP_LINE,
    MAX_EDGES,
    MAX_NODES,
    TRUNCATED_NOTE,
    card_diagrams,
    diagram_view,
)
from panel_model import experiment_section, panel_text

from mlsec_planner.contracts import CheckName


def _clean(text: str, limit: int) -> str:
    return panel_text(text, limit)


def _cards():
    plain = build_card(mia_request())
    flagged = build_card(
        mia_request(
            findings=[
                finding(CheckName.SAMPLE_SIZE, "N3"),
                finding(CheckName.BASELINE, "B1", "blocker"),
            ]
        )
    )
    other = build_card(
        mia_request(
            design=design(config=mia_config(n_members=1500, k=7, seeds=[1, 2, 3]), estimate=None)
        )
    )
    return [plain, flagged, other]


@pytest.mark.parametrize("developer", [False, True])
@pytest.mark.parametrize("idx", [0, 1, 2])
def test_view_has_the_nodes_edges_tags_and_labels_of_the_spec(idx: int, developer: bool) -> None:
    card = _cards()[idx]
    specs = [pipeline_spec(card, developer), threat_spec(card)]
    views, note = card_diagrams(card, _clean, developer)
    assert note is None and [v.kind for v in views] == ["pipeline", "threat"]
    for spec, view in zip(specs, views, strict=True):
        assert (view.width, view.height) == (spec.width, spec.height)
        assert [(n.id, n.x, n.y, n.w, n.h) for n in view.nodes] == [
            (n.id, n.x, n.y, n.w, n.h) for n in spec.nodes
        ]
        assert [tuple(t.t for t in n.lines) for n in view.nodes] == [n.lines for n in spec.nodes]
        assert [(n.tag.status, n.tag.text) if n.tag else None for n in view.nodes] == [
            (n.tag.status, n.tag.text) if n.tag else None for n in spec.nodes
        ]
        assert [(e.src, e.dst, e.label, e.x1, e.y1, e.x2, e.y2) for e in view.edges] == [
            (e.src, e.dst, e.label, e.x1, e.y1, e.x2, e.y2) for e in spec.edges
        ]
        assert [(b.id, b.x, b.y, b.w, b.h, b.label) for b in view.bands] == [
            (b.id, b.x, b.y, b.w, b.h, b.label) for b in spec.bands
        ]
        assert [(lb.x, lb.y, lb.text) for lb in view.labels] == [
            (lb.x, lb.y, lb.text) for lb in spec.labels
        ]
        assert view.truncated is None


def test_no_diagrams_for_prose_and_stub_only_the_fixed_note() -> None:
    for req in (prose_request(), stub_request()):
        views, note = card_diagrams(build_card(req), _clean)
        assert views == () and note == "No threat-model sketch for this template."


def test_arrowheads_point_along_the_edge_with_the_tip_on_the_end() -> None:
    view = card_diagrams(_cards()[0], _clean)[0][0]
    for e in view.edges:
        nums = [int(x) for x in re.findall(r"-?\d+", e.head)]
        assert len(nums) == 6 and (nums[0], nums[1]) == (e.x2, e.y2)
        assert e.head.startswith("M") and e.head.endswith("Z")
        for x, y in ((nums[2], nums[3]), (nums[4], nums[5])):  # base points lie behind the tip
            assert abs(x - e.x1) + abs(y - e.y1) < abs(e.x2 - e.x1) + abs(e.y2 - e.y1)


def test_long_text_is_squeezed_and_short_text_is_not() -> None:
    view = card_diagrams(_cards()[0], _clean)[0][0]
    short = next(n for n in view.nodes if n.id == "dataset")
    assert all(t.fit is None for t in short.lines)
    node = Node(id="a", x=0, y=0, w=192, h=88, lines=("x" * 60,))
    spec = DiagramSpec(kind="pipeline", width=200, height=100, nodes=(node,), edges=())
    assert diagram_view(spec, _clean).nodes[0].lines[0].fit == 180


def test_text_is_cleaned_and_capped() -> None:
    evil = "a‮b​c\x00" + "x" * 500
    node = Node(id="n‮1", x=0, y=0, w=100, h=50, lines=(evil,))
    edge = Edge(src="n‮1", dst="n‮1", label=evil, x1=0, y1=0, x2=10, y2=0)
    spec = DiagramSpec(kind="pipeline", width=200, height=100, nodes=(node,), edges=(edge,))
    view = diagram_view(spec, _clean)
    text = view.nodes[0].lines[0].t
    assert text.startswith("abc") and len(text) <= CAP_LINE and "‮" not in text
    assert view.nodes[0].id == "n1"
    assert view.edges[0].label and len(view.edges[0].label) <= CAP_LINE
    assert view.truncated is None


def test_caps_drop_nodes_and_their_edges_with_an_honest_note() -> None:
    total = MAX_NODES + 5
    nodes = tuple(Node(id=f"n{i}", x=i, y=0, w=1, h=1, lines=("t",)) for i in range(total))
    edges = tuple(
        Edge(src=f"n{i % total}", dst=f"n{(i + 1) % total}", label=None, x1=0, y1=0, x2=1, y2=1)
        for i in range(MAX_EDGES + 20)
    )
    spec = DiagramSpec(kind="pipeline", width=9, height=9, nodes=nodes, edges=edges)
    view = diagram_view(spec, _clean)
    assert len(view.nodes) == MAX_NODES and len(view.edges) <= MAX_EDGES
    kept = {n.id for n in view.nodes}
    assert all(e.src in kept and e.dst in kept for e in view.edges)
    assert view.truncated == TRUNCATED_NOTE


def test_the_panel_props_carry_the_diagrams_json_safe_and_deterministic() -> None:
    card = _cards()[1]
    a = experiment_section(card, developer=False)
    assert a == experiment_section(card, developer=False)
    assert [d.kind for d in a.diagrams] == ["pipeline", "threat"]
    dumped = json.loads(json.dumps(a.model_dump(mode="json")))
    texts = [n["tag"]["text"] for n in dumped["diagrams"][0]["nodes"] if n["tag"]]
    assert "warn · sample size" in texts and "block · baselines" in texts
    dev = experiment_section(card, developer=True)
    assert any(n.tag and n.tag.text == "warn · N3" for n in dev.diagrams[0].nodes)
    assert experiment_section(build_card(prose_request())).diagrams == ()
