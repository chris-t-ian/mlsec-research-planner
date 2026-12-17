"""SVG view model of the experiment diagrams (pure: imports neither chainlit nor plotly).

Built only from a typed ``DiagramSpec`` (card_diagram): the same nodes, edges, bands, tags and
labels, plus derived drawing data (text positions, arrowhead path, tag box). All wording is the
spec's (typed config values and static strings); every string passes the ``clean`` function the
caller injects (panel_text), so no control or bidi character reaches the panel. No colours here:
the JSX picks rp- classes by status.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from card_diagram import THREAT_NO_SKETCH, DiagramSpec, Node, pipeline_spec, threat_spec
from card_model import ExperimentCard
from pydantic import BaseModel, ConfigDict

MAX_NODES = 30
MAX_EDGES = 60
MAX_BANDS = 10
MAX_LABELS = 10
MAX_LINES = 6
CAP_LINE = 120
LINE_H = 16
CHAR_W = 6.6  # estimate of the glyph width at 12 px; longer text is squeezed with textLength
TAG_CHAR_W = 7
TAG_H = 20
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
    fit: int | None = None  # squeeze to this width (SVG textLength) when the text is long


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
    x1: int
    y1: int
    x2: int
    y2: int
    head: str  # path data of the arrowhead (a closed triangle at x2, y2)
    lx: int = 0
    ly: int = 0
    anchor: str = "middle"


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
    x: int
    y: int
    text: str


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


def _line_texts(node: Node, clean: Clean) -> tuple[TextView, ...]:
    lines = [clean(t, CAP_LINE) for t in node.lines[:MAX_LINES]]
    cx = node.x + node.w // 2
    top = node.y + node.h / 2 - (len(lines) - 1) * LINE_H / 2 + 4
    room = node.w - 12
    return tuple(
        TextView(
            t=t,
            x=cx,
            y=round(top + i * LINE_H),
            fit=room if len(t) * CHAR_W > room else None,
        )
        for i, t in enumerate(lines)
    )


def _tag(node: Node, clean: Clean) -> TagView | None:
    if node.tag is None:
        return None
    text = clean(node.tag.text, CAP_LINE)
    w = len(text) * TAG_CHAR_W + 12
    y = node.y - TAG_H - 4 if node.tag_side == "above" else node.y + node.h + 4
    return TagView(
        status=node.tag.status, text=text, x=node.x, y=y, w=w, h=TAG_H, tx=node.x + 6, ty=y + 14
    )


def _head(x1: int, y1: int, x2: int, y2: int) -> str:
    """Closed triangle with its tip at (x2, y2), pointing along the edge direction."""
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    bx, by = x2 - ux * HEAD_LEN, y2 - uy * HEAD_LEN
    px, py = -uy * HEAD_HALF, ux * HEAD_HALF
    pts = [(x2, y2), (bx + px, by + py), (bx - px, by - py)]
    return "M" + " L".join(f"{round(x)} {round(y)}" for x, y in pts) + " Z"


def _edge(src: str, dst: str, label: str | None, e: tuple[int, int, int, int]) -> EdgeView:
    x1, y1, x2, y2 = e
    mx, my = (x1 + x2) // 2, (y1 + y2) // 2
    vertical = x1 == x2
    return EdgeView(
        src=src,
        dst=dst,
        label=label,
        x1=x1,
        y1=y1,
        x2=x2,
        y2=y2,
        head=_head(x1, y1, x2, y2),
        lx=mx + 6 if vertical else mx,
        ly=my + 4 if vertical else my - 6,
        anchor="start" if vertical else "middle",
    )


def diagram_view(spec: DiagramSpec, clean: Clean) -> DiagramView:
    """Typed spec -> drawing data. Nodes, edges, bands and labels are capped; an edge whose
    node is dropped is dropped too, and the view then carries the fixed truncation note."""
    nodes = spec.nodes[:MAX_NODES]
    kept = {n.id for n in nodes}
    edges = [e for e in spec.edges if e.src in kept and e.dst in kept][:MAX_EDGES]
    bands = spec.bands[:MAX_BANDS]
    labels = spec.labels[:MAX_LABELS]
    cut = (
        len(nodes) < len(spec.nodes)
        or len(edges) < len(spec.edges)
        or len(bands) < len(spec.bands)
        or len(labels) < len(spec.labels)
    )
    return DiagramView(
        kind=spec.kind,
        title=TITLES[spec.kind],
        width=spec.width,
        height=spec.height,
        nodes=tuple(
            NodeView(
                id=clean(n.id, CAP_LINE),
                x=n.x,
                y=n.y,
                w=n.w,
                h=n.h,
                lines=_line_texts(n, clean),
                tag=_tag(n, clean),
            )
            for n in nodes
        ),
        edges=tuple(
            _edge(
                clean(e.src, CAP_LINE),
                clean(e.dst, CAP_LINE),
                None if e.label is None else clean(e.label, CAP_LINE),
                (e.x1, e.y1, e.x2, e.y2),
            )
            for e in edges
        ),
        bands=tuple(
            BandView(
                id=clean(b.id, CAP_LINE),
                x=b.x,
                y=b.y,
                w=b.w,
                h=b.h,
                label=clean(b.label, CAP_LINE),
                tx=b.x + 8,
                ty=b.y + 18,
            )
            for b in bands
        ),
        labels=tuple(LabelView(x=lb.x, y=lb.y, text=clean(lb.text, CAP_LINE)) for lb in labels),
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
