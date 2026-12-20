"""SVG diagram view model (pure, offline): same nodes, edges, tags and labels as DiagramSpec
(AC15), caps, cleaning, arrowheads, determinism, props through the panel."""

from __future__ import annotations

import itertools
import json
import re

import pytest
from card_diagram import DiagramSpec, Edge, Node, pipeline_spec, threat_spec
from card_fixtures import finding, mia_request, prose_request, stub_request
from card_model import build_card
from contract_factories import design, mia_config
from diagram_model import (
    CAP_LINE,
    LABEL_CHARS,
    MAX_EDGES,
    MAX_NODES,
    NODE_CHARS,
    TRUNCATED_NOTE,
    VIEW_W,
    card_diagrams,
    diagram_view,
    wrap,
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
        assert view.kind == spec.kind
        assert [n.id for n in view.nodes] == [n.id for n in spec.nodes]
        assert [tuple(t.t for t in n.lines) for n in view.nodes] == [n.lines for n in spec.nodes]
        assert [(n.tag.status, n.tag.text) if n.tag else None for n in view.nodes] == [
            (n.tag.status, n.tag.text) if n.tag else None for n in spec.nodes
        ]
        assert [(e.src, e.dst, e.label) for e in view.edges] == [
            (e.src, e.dst, e.label) for e in spec.edges
        ]
        assert [(b.id, b.label) for b in view.bands] == [(b.id, b.label) for b in spec.bands]
        assert [lb.text for lb in view.labels] == [lb.text for lb in spec.labels]
        assert view.truncated is None


def test_no_diagrams_for_prose_and_stub_only_the_fixed_note() -> None:
    for req in (prose_request(), stub_request()):
        views, note = card_diagrams(build_card(req), _clean)
        assert views == () and note == "No threat-model sketch for this template."


def test_the_view_box_fits_the_panel_and_everything_stays_inside_it() -> None:
    for card in _cards():
        for view in card_diagrams(card, _clean)[0]:
            assert view.width <= VIEW_W and view.height > 0
            for n in view.nodes:
                assert n.x >= 0 and n.x + n.w <= view.width and n.y + n.h <= view.height
                for t in n.lines:
                    assert len(t.t) <= NODE_CHARS and n.y <= t.y <= n.y + n.h
                if n.tag:
                    assert n.tag.x + n.tag.w <= view.width
            for e in view.edges:
                nums = [int(x) for x in re.findall(r"-?\d+", e.d + " " + e.head)]
                xs, ys = nums[0::2], nums[1::2]
                assert max(xs) <= view.width and min(xs) >= 0
                assert max(ys) <= view.height and min(ys) >= 0
            for lb in view.labels:
                assert all(len(t.t) <= LABEL_CHARS for t in lb.lines)
            nodes = sorted(view.nodes, key=lambda n: n.y)  # no node overlaps another
            for a, b in itertools.pairwise(nodes):
                assert a.y + a.h < b.y


def test_arrowheads_have_a_triangle_with_the_tip_on_the_connector_end() -> None:
    view = card_diagrams(_cards()[0], _clean)[0][0]
    assert view.edges
    for e in view.edges:
        head = [int(x) for x in re.findall(r"-?\d+", e.head)]
        end = [int(x) for x in re.findall(r"-?\d+", e.d)][-2:]
        assert len(head) == 6 and head[:2] == end
        assert e.head.startswith("M") and e.head.endswith("Z")


def test_long_text_is_wrapped_to_at_most_two_lines_per_source_line() -> None:
    node = Node(id="a", x=0, y=0, w=192, h=88, lines=("word " * 40, "x" * 200))
    spec = DiagramSpec(kind="pipeline", width=200, height=100, nodes=(node,), edges=())
    texts = [t.t for t in diagram_view(spec, _clean).nodes[0].lines]
    assert 1 < len(texts) <= 4 and all(len(t) <= NODE_CHARS for t in texts)
    assert wrap("", 10, 2) == [] and wrap("ab cd", 10, 2) == ["ab cd"]
    assert wrap("a" * 25, 10, 2) == ["a" * 10, "a" * 9 + "…"]


def test_empty_cyclic_zero_length_and_self_edges_do_not_break_the_view() -> None:
    empty = diagram_view(
        DiagramSpec(kind="pipeline", width=1, height=1, nodes=(), edges=()), _clean
    )
    assert empty.nodes == () and empty.edges == () and empty.height > 0 and empty.truncated is None
    a = Node(id="a", x=0, y=0, w=10, h=10, lines=("a",))
    b = Node(id="b", x=0, y=20, w=10, h=10, lines=("b",))

    def e(s: str, d: str) -> Edge:
        return Edge(src=s, dst=d, label=None, x1=5, y1=5, x2=5, y2=5)  # zero-length in the spec

    spec = DiagramSpec(
        kind="pipeline",
        width=1,
        height=1,
        nodes=(a, b),
        edges=(e("a", "b"), e("b", "a"), e("a", "a")),
    )
    view = diagram_view(spec, _clean)
    assert [(x.src, x.dst) for x in view.edges] == [("a", "b"), ("b", "a"), ("a", "a")]
    assert all(x.d.startswith("M") and x.head.endswith("Z") for x in view.edges)
    unknown = DiagramSpec(kind="pipeline", width=1, height=1, nodes=(a,), edges=(e("a", "zz"),))
    cut = diagram_view(unknown, _clean)
    assert cut.edges == () and cut.truncated == TRUNCATED_NOTE  # one note covers both cuts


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


def test_column_layout_arrows_tags_labels_and_bands_do_not_collide() -> None:
    """Forward arrows run down the centre; tags sit inside their box; each edge label has its own
    row in the gap above its target, clear of boxes, band borders and band titles; unconnected
    nodes (the run grid) come last."""
    from diagram_model import BAND_CHARS, SPINE_X

    for card in _cards():
        for view in card_diagrams(card, _clean)[0]:
            boxes = {n.id: n for n in view.nodes}
            for n in view.nodes:
                if n.tag:
                    assert n.x < n.tag.x and n.tag.x + n.tag.w < n.x + n.w
                    assert n.y < n.tag.y and n.tag.y + n.tag.h < min(t.y for t in n.lines)
            rows = []
            for e in view.edges:
                nums = [int(x) for x in re.findall(r"-?\d+", e.d)]
                if len(nums) == 4:  # forward: a vertical line at the centre
                    assert nums[0] == nums[2] == SPINE_X
                if e.label:
                    dst = boxes[e.dst]
                    assert e.ly < dst.y and all(
                        not (n.y - 4 <= e.ly <= n.y + n.h + 4) for n in view.nodes
                    )
                    for b in view.bands:
                        assert abs(e.ly - b.y) > 4 and abs(e.ly - (b.y + b.h)) > 4
                        assert not (b.y <= e.ly <= b.lines[-1].y + 4)
                    rows.append(e.ly)
            assert len(rows) == len(set(rows))  # one row per label
            for b in view.bands:
                assert b.lines and all(len(t.t) <= BAND_CHARS for t in b.lines)
            if view.kind == "pipeline":
                assert max(view.nodes, key=lambda n: n.y).id == "runs"


def test_threat_model_shows_the_flow_into_the_membership_score() -> None:
    view = card_diagrams(_cards()[0], _clean)[0][1]
    assert {(e.src, e.dst) for e in view.edges} == {
        ("train", "generator"),
        ("generator", "synthetic"),
        ("synthetic", "score"),
        ("reference", "score"),
    }
