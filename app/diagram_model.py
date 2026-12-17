"""SVG view model of the experiment diagrams (pure: imports neither chainlit nor plotly).

Built only from a typed ``DiagramSpec`` (card_diagram): the same nodes, edges, bands, tags and
labels, laid out again for the narrow panel: one column, top to bottom, in spec order, view box
``VIEW_W`` wide so the drawing is never wider than its box (vertical scrolling only). Forward
neighbours are joined by a straight arrow, every other edge runs in a lane at the right. Long
text is wrapped here (bounded). All wording is the spec's (typed config values and static
strings); every string passes the ``clean`` function the caller injects (panel_text). No
colours here: the JSX picks rp- classes by status.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from card_diagram import THREAT_NO_SKETCH, DiagramSpec, Node, pipeline_spec, threat_spec
from card_model import ExperimentCard
from pydantic import BaseModel, ConfigDict

VIEW_W = 420
MAX_NODES = 30
MAX_EDGES = 60
MAX_BANDS = 10
MAX_LABELS = 10
MAX_LINES = 6
CAP_LINE = 120
CAP_TAG = 40
LINE_H = 16
CHAR_W = 6.6  # estimate of the glyph width at 12 px
NODE_X = 10
NODE_W = 330
NODE_CHARS = int((NODE_W - 16) / CHAR_W)
LABEL_CHARS = 58
ARROW_X = NODE_X + NODE_W - 24
LANE_X = 352
LANE_STEP = 12
LANES = 5
TAG_CHAR_W = 7
TAG_H = 20
BAND_HEAD = 22
HEAD_LEN = 9
HEAD_HALF = 4
TRUNCATED_NOTE = "Diagram truncated: some nodes or edges are not shown."
TITLES = {"pipeline": "Pipeline", "threat": "Threat model"}

Clean = Callable[[str, int], str]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class TextView(_Frozen):
    t: str
    x: int
    y: int


class TagView(_Frozen):
    status: str
    text: str
    x: int
    y: int
    w: int
    h: int
    tx: int
    ty: int


class NodeView(_Frozen):
    id: str
    x: int
    y: int
    w: int
    h: int
    lines: tuple[TextView, ...]
    tag: TagView | None = None


class EdgeView(_Frozen):
    src: str
    dst: str
    label: str | None
    d: str  # path data of the connector
    head: str  # path data of the arrowhead (a closed triangle at the end of the connector)
    lx: int = 0
    ly: int = 0
    anchor: str = "end"


class BandView(_Frozen):
    id: str
    x: int
    y: int
    w: int
    h: int
    label: str
    tx: int
    ty: int


class LabelView(_Frozen):
    text: str
    lines: tuple[TextView, ...]


class DiagramView(_Frozen):
    kind: str
    title: str
    width: int
    height: int
    nodes: tuple[NodeView, ...]
    edges: tuple[EdgeView, ...]
    bands: tuple[BandView, ...] = ()
    labels: tuple[LabelView, ...] = ()
    truncated: str | None = None


def wrap(text: str, width: int, max_lines: int) -> list[str]:
    """Word wrap to ``width`` characters, at most ``max_lines`` lines (last one ends in an
    ellipsis when cut). Words longer than a line are split. Bounded by the text length."""
    lines: list[str] = []
    cur = ""
    for word in text.split():
        while len(word) > width:
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(word[:width])
            word = word[width:]
        if cur and len(cur) + 1 + len(word) <= width:
            cur += " " + word
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][: max(width - 1, 0)].rstrip() + "…"
    return lines


def _head(x1: float, y1: float, x2: float, y2: float) -> str:
    """Closed triangle with its tip at (x2, y2), pointing along (x1, y1) -> (x2, y2)."""
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    bx, by = x2 - ux * HEAD_LEN, y2 - uy * HEAD_LEN
    px, py = -uy * HEAD_HALF, ux * HEAD_HALF
    pts = [(x2, y2), (bx + px, by + py), (bx - px, by - py)]
    return "M" + " L".join(f"{round(x)} {round(y)}" for x, y in pts) + " Z"


def _path(points: list[tuple[int, int]]) -> str:
    return "M" + " L".join(f"{x} {y}" for x, y in points)


def diagram_view(spec: DiagramSpec, clean: Clean) -> DiagramView:
    """Typed spec -> drawing data. Nodes, edges, bands and labels are capped; an edge whose
    node is not shown is dropped. Either cut gives the one fixed truncation note."""
    nodes = spec.nodes[:MAX_NODES]
    index = {n.id: i for i, n in enumerate(nodes)}
    edges = [e for e in spec.edges if e.src in index and e.dst in index][:MAX_EDGES]
    bands = spec.bands[:MAX_BANDS]
    labels = spec.labels[:MAX_LABELS]
    cut = (
        len(nodes) < len(spec.nodes)
        or len(edges) < len(spec.edges)
        or len(bands) < len(spec.bands)
        or len(labels) < len(spec.labels)
    )

    def band_of(n: Node) -> int | None:
        for j, b in enumerate(bands):
            if b.x <= n.x and n.x + n.w <= b.x + b.w and b.y <= n.y and n.y + n.h <= b.y + b.h:
                return j
        return None

    labelled: dict[int, int] = {}
    for e in edges:
        if e.label is not None:
            labelled[index[e.src]] = labelled.get(index[e.src], 0) + 1

    node_views: list[NodeView] = []
    band_rows: dict[int, list[int]] = {}  # band index -> [top, bottom]
    gaps: list[int] = []  # y of the bottom of each node
    tops: list[int] = []  # y where an arrow into the node ends (tag or node top)
    y = 8
    prev_band: int | None = None
    for i, n in enumerate(nodes):
        b = band_of(n)
        if b is not None and b != prev_band:
            band_rows[b] = [y, y]
            y += BAND_HEAD
        prev_band = b
        tag = None
        top = y
        if n.tag is not None:
            text = clean(n.tag.text, CAP_TAG)
            tag = TagView(
                status=n.tag.status,
                text=text,
                x=NODE_X,
                y=y,
                w=len(text) * TAG_CHAR_W + 12,
                h=TAG_H,
                tx=NODE_X + 6,
                ty=y + 14,
            )
            y += TAG_H + 4
        raw = [clean(t, CAP_LINE) for t in n.lines]
        wrapped: list[str] = []
        for t in raw:
            wrapped.extend(wrap(t, NODE_CHARS, 2))
        wrapped = wrapped[:MAX_LINES]
        h = LINE_H * max(len(wrapped), 1) + 16
        node_views.append(
            NodeView(
                id=clean(n.id, CAP_LINE),
                x=NODE_X,
                y=y,
                w=NODE_W,
                h=h,
                lines=tuple(
                    TextView(t=t, x=NODE_X + NODE_W // 2, y=y + 8 + LINE_H * (k + 1) - 4)
                    for k, t in enumerate(wrapped)
                ),
                tag=tag,
            )
        )
        tops.append(top)
        y += h
        gaps.append(y)
        if b is not None:
            band_rows[b][1] = y + 8
        y += 22 + 14 * labelled.get(i, 0)
    y += 4
    label_views: list[LabelView] = []
    for lb in labels:
        text = clean(lb.text, CAP_LINE * 2)
        rows = wrap(text, LABEL_CHARS, 3)
        label_views.append(
            LabelView(
                text=text,
                lines=tuple(
                    TextView(t=t, x=NODE_X, y=y + 12 + LINE_H * k) for k, t in enumerate(rows)
                ),
            )
        )
        y += LINE_H * max(len(rows), 1) + 8

    edge_views: list[EdgeView] = []
    lane = 0
    used: dict[int, int] = {}
    for e in edges:
        s, d = index[e.src], index[e.dst]
        label = None if e.label is None else clean(e.label, CAP_LINE)
        k = used.get(s, 0)
        if label is not None:
            used[s] = k + 1
        ly = gaps[s] + 12 + 14 * k
        if d == s + 1:
            x1, y1, x2, y2 = ARROW_X, gaps[s], ARROW_X, tops[d]
            pts = [(x1, y1), (x2, y2)]
            head = _head(x1, y1, x2, y2)
        else:
            lx = LANE_X + LANE_STEP * (lane % LANES)
            lane += 1
            sx = NODE_X + NODE_W
            sy = node_views[s].y + node_views[s].h // 2
            ty = node_views[d].y + node_views[d].h // 2
            if d == s:
                ty = sy + 12
            pts = [(sx, sy), (lx, sy), (lx, ty), (sx, ty)]
            head = _head(lx, ty, sx, ty)
        edge_views.append(
            EdgeView(
                src=clean(e.src, CAP_LINE),
                dst=clean(e.dst, CAP_LINE),
                label=label,
                d=_path(pts),
                head=head,
                lx=ARROW_X - 6,
                ly=ly,
            )
        )

    return DiagramView(
        kind=spec.kind,
        title=TITLES[spec.kind],
        width=VIEW_W,
        height=y + 8,
        nodes=tuple(node_views),
        edges=tuple(edge_views),
        bands=tuple(
            BandView(
                id=clean(bands[j].id, CAP_LINE),
                x=2,
                y=top,
                w=VIEW_W - 4,
                h=bottom - top,
                label=clean(bands[j].label, CAP_LINE),
                tx=NODE_X,
                ty=top + 15,
            )
            for j, (top, bottom) in sorted(band_rows.items())
        ),
        labels=tuple(label_views),
        truncated=TRUNCATED_NOTE if cut else None,
    )


def card_diagrams(
    card: ExperimentCard, clean: Clean, developer: bool = False
) -> tuple[tuple[DiagramView, ...], str | None]:
    """The diagrams of a card (pipeline, threat sketch) and the fixed note when there is no
    threat-model sketch for the template (as in the text copy)."""
    specs = [s for s in (pipeline_spec(card, developer), threat_spec(card)) if s is not None]
    note = THREAT_NO_SKETCH if threat_spec(card) is None else None
    return tuple(diagram_view(s, clean) for s in specs), note
