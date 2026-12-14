"""Plotly figure from a ``DiagramSpec`` (imports plotly, not chainlit). Deterministic: the same
spec gives the same figure JSON."""

from __future__ import annotations

import html

import plotly.graph_objects as go
from card_diagram import DiagramSpec, Node

_TAG_COLOR = {
    "pass": "#1b7f3b",
    "warning": "#b25e00",
    "blocker": "#b3261e",
    "not_applicable": "#666666",
    "not_run": "#666666",
}
_TAG_W_PER_CHAR = 7
_TAG_H = 20


def _t(text: str) -> str:
    return html.escape(text)  # Plotly decodes entities and renders them as plain text


def _tag_box(node: Node) -> tuple[int, int, int, int]:
    assert node.tag is not None
    w = len(node.tag.text) * _TAG_W_PER_CHAR + 12
    y = node.y - _TAG_H - 4 if node.tag_side == "above" else node.y + node.h + 4
    return node.x, y, node.x + w, y + _TAG_H


def figure_from_spec(spec: DiagramSpec) -> go.Figure:
    shapes: list[dict] = []
    annotations: list[dict] = []
    for band in spec.bands:
        shapes.append(
            dict(
                type="rect",
                x0=band.x,
                y0=band.y,
                x1=band.x + band.w,
                y1=band.y + band.h,
                line=dict(color="#888888", dash="dot", width=1),
                fillcolor="rgba(0,0,0,0.03)",
                layer="below",
            )
        )
        annotations.append(
            dict(
                x=band.x + 8,
                y=band.y + 8,
                text=_t(band.label),
                showarrow=False,
                xanchor="left",
                yanchor="top",
                font=dict(size=12, color="#444444"),
            )
        )
    for node in spec.nodes:
        shapes.append(
            dict(
                type="rect",
                x0=node.x,
                y0=node.y,
                x1=node.x + node.w,
                y1=node.y + node.h,
                line=dict(color="#333333", width=1.5),
                fillcolor="#ffffff",
            )
        )
        annotations.append(
            dict(
                x=node.x + node.w / 2,
                y=node.y + node.h / 2,
                text="<br>".join(_t(line) for line in node.lines),
                showarrow=False,
                font=dict(size=11, color="#111111"),
            )
        )
        if node.tag is not None:
            x0, y0, x1, y1 = _tag_box(node)
            color = _TAG_COLOR[node.tag.status]
            shapes.append(
                dict(type="rect", x0=x0, y0=y0, x1=x1, y1=y1, line=dict(color=color, width=1))
            )
            annotations.append(
                dict(
                    x=(x0 + x1) / 2,
                    y=(y0 + y1) / 2,
                    text=_t(node.tag.text),
                    showarrow=False,
                    font=dict(size=10, color=color),
                )
            )
    for edge in spec.edges:
        annotations.append(
            dict(
                x=edge.x2,
                y=edge.y2,
                ax=edge.x1,
                ay=edge.y1,
                xref="x",
                yref="y",
                axref="x",
                ayref="y",
                text="",
                showarrow=True,
                arrowhead=2,
                arrowwidth=1.5,
                arrowcolor="#333333",
            )
        )
        if edge.label:
            annotations.append(
                dict(
                    x=(edge.x1 + edge.x2) / 2,
                    y=(edge.y1 + edge.y2) / 2 - (0 if edge.x1 == edge.x2 else 10),
                    text=_t(edge.label),
                    showarrow=False,
                    xanchor="left" if edge.x1 == edge.x2 else "center",
                    xshift=6 if edge.x1 == edge.x2 else 0,
                    font=dict(size=10, color="#444444"),
                    bgcolor="#ffffff",
                )
            )
    for label in spec.labels:
        annotations.append(
            dict(
                x=label.x,
                y=label.y,
                text=_t(label.text),
                showarrow=False,
                xanchor="left",
                font=dict(size=12, color="#222222"),
            )
        )
    fig = go.Figure()
    fig.update_layout(
        shapes=shapes,
        annotations=annotations,
        width=spec.width,
        height=spec.height,
        margin=dict(l=8, r=8, t=8, b=8),
        xaxis=dict(range=[-4, spec.width + 4], visible=False, fixedrange=True),
        yaxis=dict(range=[spec.height, 0], visible=False, fixedrange=True, scaleanchor="x"),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        showlegend=False,
    )
    return fig
