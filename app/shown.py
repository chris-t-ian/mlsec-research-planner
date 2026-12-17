"""Text of a gate as it is SHOWN (pure: no chainlit, no plotly, no LLM).

Display only: paper ids become author-year labels (``citations``). The raw text stays in the
view models' sources; quote verification never sees this output.
"""

from __future__ import annotations

from citations import Citations

from mlsec_planner.agent.planner.report_markdown import escape_md


def prose(text: str, cite: Citations | None = None) -> str:
    """Free prose with paper ids replaced by "(Label)" (plain text, not escaped)."""
    return cite.apply(text) if cite else text


def md_text(text: str, cite: Citations | None = None) -> str:
    """Chat Markdown of free text: ids replaced, then ``escape_md``."""
    return escape_md(prose(text, cite))
