"""Text of a gate as it is SHOWN (pure: no chainlit, no plotly, no LLM).

Display only: paper ids become author-year labels (``citations``) and LaTeX residue is cleaned
(``display_text``). The raw text stays in the contract values; quote verification never sees
this output. Panel side: ``panel_model`` builds structured segments from the same two steps.
"""

from __future__ import annotations

import re
from typing import Any

from citations import Citations
from display_text import latex_segments

from mlsec_planner.agent.planner.report_markdown import escape_md

_BLANKS = re.compile(r"\s+")
_MARKER = {"i": "*", "b": "**"}


def prose(text: str, cite: Citations | None = None) -> str:
    """Free prose with paper ids replaced by "(Label)" (plain text, not escaped)."""
    return cite.apply(text) if cite else text


_PARAGRAPH = re.compile(r"\n[ \t]*\n\s*")


def _paragraphs(segs: tuple[tuple[str, str], ...]) -> list[list[tuple[str, str]]]:
    """The segments split at blank lines (a single line break is just a blank)."""
    paras: list[list[tuple[str, str]]] = [[]]
    for style, t in segs:
        first, *rest = _PARAGRAPH.split(t)
        paras[-1].append((style, first))
        for piece in rest:
            paras.append([(style, piece)])
    return [p for p in paras if any(t.strip() for _, t in p)]


def _md_paragraph(segs: list[tuple[str, str]]) -> str:
    if all(style == "" for style, _ in segs):
        return escape_md("".join(t for _, t in segs))
    out: list[str] = []
    for style, t in segs:
        core = t.strip()
        if not core:
            out.append(" ")
            continue
        lead = " " if t[:1].isspace() else ""
        trail = " " if t[-1:].isspace() else ""
        mark = _MARKER.get(style, "")
        out.append(f"{lead}{mark}{escape_md(core)}{mark}{trail}")
    return _BLANKS.sub(" ", "".join(out)).strip()


def md_text(text: str, cite: Citations | None = None) -> str:
    """Chat Markdown of free text: ids replaced, LaTeX cleaned, every piece through
    ``escape_md``; the emphasis markers (``*x*`` italic, ``**x**`` bold) are added by code
    around escaped text, never taken from the input. Blank lines between paragraphs are kept
    (each paragraph is escaped on its own, so none can start a heading or list of its own);
    a single line break is a blank."""
    paras = _paragraphs(latex_segments(prose(text, cite)))
    if not paras:
        return ""
    return "\n\n".join(_md_paragraph(p) for p in paras)


def md_inline(text: str, cite: Citations | None = None) -> str:
    """Like ``md_text`` but always ONE line (every line break is a blank): for list items,
    quotes and inline label slots ("Overlap:", "- ~~quote~~ not found in source"), where a
    paragraph break would split the item and detach its flag."""
    segs = [(style, t.replace("\n", " ")) for style, t in latex_segments(prose(text, cite))]
    return _md_paragraph(segs) if any(t.strip() for _, t in segs) else ""


def evidence_texts(evidence: Any) -> list[str]:
    """The prose of the closest-work entries (where paper ids can be named)."""
    return [t for e in evidence for t in (e.overlap, e.difference)]


def gate1_texts(view: Any) -> list[str]:
    return [*evidence_texts(view.evidence), view.restated_idea]


def card_texts(card: Any) -> list[str]:
    return [
        *evidence_texts(card.evidence),
        card.lead or "",
        card.rationale,
        card.expected_outcome,
        card.falsified_if,
        *card.threats_to_validity,
    ]
