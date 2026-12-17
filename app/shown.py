"""Text of a gate as it is SHOWN (pure: no chainlit, no plotly, no LLM).

Display only: paper ids become author-year labels (``citations``) and LaTeX residue is cleaned
(``display_text``). The raw text stays in the contract values; quote verification never sees
this output. Panel side: ``panel_model`` builds structured segments from the same two steps.
"""

from __future__ import annotations

import re

from citations import Citations
from display_text import latex_segments

from mlsec_planner.agent.planner.report_markdown import escape_md

_BLANKS = re.compile(r"\s+")
_MARKER = {"i": "*", "b": "**"}


def prose(text: str, cite: Citations | None = None) -> str:
    """Free prose with paper ids replaced by "(Label)" (plain text, not escaped)."""
    return cite.apply(text) if cite else text


def md_text(text: str, cite: Citations | None = None) -> str:
    """Chat Markdown of free text: ids replaced, LaTeX cleaned, every piece through
    ``escape_md``; the emphasis markers (``*x*`` italic, ``**x**`` bold) are added by code
    around escaped text, never taken from the input."""
    segs = latex_segments(prose(text, cite))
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
