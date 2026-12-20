"""Diagram specs of the Experiment Card (pure: imports neither chainlit nor plotly).

A ``DiagramSpec`` holds fixed coordinates per template and only typed values of the validated
config (ints, Literal values) plus static wording. No LLM free text ever enters a spec.
The wording of the threat-model sketch is Chris-owned and taken from the base spec section 7.
"""

from __future__ import annotations

from typing import Literal

from card_model import STATUS_WORD, ExperimentCard, Status, check_label, node_status
from pydantic import BaseModel, ConfigDict

from mlsec_planner.contracts import ADULT_N_RECORDS, CheckName, MIAGenLRAConfig

NODE_W = 192
NODE_H = 88
CANVAS_W = 1152
CANVAS_H = 352

THREAT_NO_SKETCH = "No threat-model sketch for this template."
THREAT_NOT_ACCESSIBLE = (
    "Not accessible to the attacker: training records, model weights, queries to the generator."
)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Tag(_Frozen):
    status: Status
    text: str  # status word plus row id or check name, e.g. "warn · N3"


class Node(_Frozen):
    id: str
    x: int
    y: int
    w: int
    h: int
    lines: tuple[str, ...]
    tag: Tag | None = None
    tag_side: Literal["above", "below"] = "above"


class Edge(_Frozen):
    src: str
    dst: str
    label: str | None
    x1: int
    y1: int
    x2: int
    y2: int


class Band(_Frozen):
    id: str
    x: int
    y: int
    w: int
    h: int
    label: str


class Label(_Frozen):
    x: int
    y: int
    text: str


class DiagramSpec(_Frozen):
    kind: Literal["pipeline", "threat"]
    width: int
    height: int
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    bands: tuple[Band, ...] = ()
    labels: tuple[Label, ...] = ()


def _anchor(node: Node, side: str) -> tuple[int, int]:
    return {
        "right": (node.x + node.w, node.y + node.h // 2),
        "left": (node.x, node.y + node.h // 2),
        "top": (node.x + node.w // 2, node.y),
        "bottom": (node.x + node.w // 2, node.y + node.h),
    }[side]


def _edge(
    nodes: dict[str, Node], src: str, src_side: str, dst: str, dst_side: str, label: str | None
) -> Edge:
    x1, y1 = _anchor(nodes[src], src_side)
    x2, y2 = _anchor(nodes[dst], dst_side)
    return Edge(src=src, dst=dst, label=label, x1=x1, y1=y1, x2=x2, y2=y2)


def _tag(card: ExperimentCard, check: CheckName, rows: tuple[str, ...], developer: bool) -> Tag:
    """Status word plus the row ids (developer view) or the plain check label (user view)."""
    status, ids = node_status(card, check, rows)
    what = ids if developer else check_label(check.value).lower()
    return Tag(status=status, text=f"{STATUS_WORD[status]} · {what}")


def pipeline_spec(card: ExperimentCard, developer: bool = False) -> DiagramSpec | None:
    """Pipeline diagram for mia_gen_lra; None for every other template and prose-only.
    ``developer``: tags name check row ids, otherwise the plain check label."""
    cfg = card.config
    if not isinstance(cfg, MIAGenLRAConfig):
        return None
    n = len(cfg.seeds)
    nodes_list = [
        Node(
            id="dataset",
            x=0,
            y=40,
            w=NODE_W,
            h=NODE_H,
            lines=(cfg.dataset.capitalize(), f"{ADULT_N_RECORDS:,} records"),
        ),
        Node(
            id="sample",
            x=240,
            y=40,
            w=NODE_W,
            h=NODE_H,
            lines=("Sample T, R, H", f"T = {cfg.n_members:,}, R = {cfg.n_reference:,}"),
        ),
        Node(
            id="fit",
            x=480,
            y=40,
            w=NODE_W,
            h=NODE_H,
            lines=(f"Fit {cfg.generator.upper()} on T", f"{cfg.generator_epochs:,} epochs"),
            tag=_tag(card, CheckName.BUDGET, ("C1", "C2", "C3"), developer),
        ),
        Node(
            id="synthetic",
            x=720,
            y=40,
            w=NODE_W,
            h=NODE_H,
            lines=("Synthetic S", f"S = {cfg.n_synthetic:,}"),
            tag=_tag(card, CheckName.SAMPLE_SIZE, ("N3",), developer),
        ),
        Node(
            id="runs",
            x=960,
            y=52,
            w=NODE_W,
            h=64,
            lines=("Run grid", f"{n} seeds x 1 generator = {n} runs"),
            tag=_tag(card, CheckName.SEEDS, ("S1",), developer),
        ),
        Node(
            id="eval",
            x=240,
            y=224,
            w=NODE_W,
            h=NODE_H,
            lines=(
                "Eval set",
                f"{cfg.n_target_members:,} members",
                f"{cfg.n_target_nonmembers:,} non-members",
            ),
            tag=_tag(card, CheckName.SAMPLE_SIZE, ("N2",), developer),
            tag_side="below",
        ),
        Node(
            id="attack",
            x=720,
            y=224,
            w=NODE_W,
            h=NODE_H,
            lines=(f"Gen-LRA, k = {cfg.k}", "baselines:", ", ".join(cfg.baselines)),
            tag=_tag(card, CheckName.BASELINE, ("B1", "B2"), developer),
            tag_side="below",
        ),
        Node(
            id="metrics",
            x=960,
            y=224,
            w=NODE_W,
            h=NODE_H,
            lines=(*cfg.metrics, *(f"{m} (secondary)" for m in cfg.secondary_metrics)),
        ),
    ]
    nodes = {nd.id: nd for nd in nodes_list}
    edges = (
        _edge(nodes, "dataset", "right", "sample", "left", None),
        _edge(nodes, "sample", "right", "fit", "left", None),
        _edge(nodes, "fit", "right", "synthetic", "left", None),
        _edge(nodes, "sample", "bottom", "eval", "top", "T and H"),
        _edge(nodes, "synthetic", "bottom", "attack", "top", "synthetic data only"),
        _edge(nodes, "eval", "right", "attack", "left", "targets + R"),
        _edge(nodes, "attack", "right", "metrics", "left", None),
    )
    return DiagramSpec(
        kind="pipeline",
        width=CANVAS_W,
        height=CANVAS_H,
        nodes=tuple(nodes_list),
        edges=edges,
    )


def threat_spec(card: ExperimentCard) -> DiagramSpec | None:
    """Static threat-model sketch; one entry (mia_gen_lra). No dynamic values."""
    if card.template != "mia_gen_lra":
        return None
    nodes_list = [
        Node(id="train", x=24, y=48, w=NODE_W, h=NODE_H, lines=("Training data T",)),
        Node(id="generator", x=240, y=48, w=NODE_W, h=NODE_H, lines=("Generator",)),
        Node(id="synthetic", x=520, y=48, w=NODE_W, h=NODE_H, lines=("Synthetic S",)),
        Node(id="reference", x=520, y=168, w=NODE_W, h=NODE_H, lines=("Reference R",)),
        Node(id="score", x=928, y=108, w=NODE_W, h=NODE_H, lines=("Membership score",)),
    ]
    nodes = {nd.id: nd for nd in nodes_list}
    return DiagramSpec(
        kind="threat",
        width=CANVAS_W,
        height=CANVAS_H,
        nodes=tuple(nodes_list),
        edges=(
            _edge(nodes, "train", "right", "generator", "left", None),
            _edge(nodes, "generator", "right", "synthetic", "left", "released"),
            _edge(nodes, "synthetic", "right", "score", "left", None),
            _edge(nodes, "reference", "right", "score", "left", None),
        ),
        bands=(
            Band(id="holder", x=0, y=0, w=456, h=288, label="Data holder"),
            Band(
                id="attacker",
                x=496,
                y=0,
                w=656,
                h=288,
                label="Attacker, no-box: sees S and R only",
            ),
        ),
        labels=(Label(x=0, y=320, text=THREAT_NOT_ACCESSIBLE),),
    )
