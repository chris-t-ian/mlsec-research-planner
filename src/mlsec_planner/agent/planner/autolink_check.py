"""Simulation of the Chainlit frontend's GFM autolink step, for tests and runtime checks.

Chainlit 2.12.0 (remark-gfm) removes markdown backslash escapes first and then runs two
find-and-replace regexes over the text, but only when the character before the match is the
start of the text, whitespace or punctuation:

* ``(https?://|www(?=\\.))([-.\\w]+)([^ \\t\\r\\n]*)`` (case-insensitive)
* ``([-.\\w+]+)@([-\\w]+(?:\\.[-\\w]+)+)``

So ``https\\://evil/x`` still becomes a clickable link. ``escape_md`` defeats both by putting
U+2060 WORD JOINER (neither whitespace nor punctuation, not matched by ``\\w``) in front of
every scheme / ``www`` and before every ``@``. `autolinks` returns what the frontend would
link in a markdown string; an empty list means none.
"""

from __future__ import annotations

import re
import unicodedata

_ESCAPABLE = re.compile(r"\\([!-/:-@\[-`{-~])")
_URL = re.compile(r"(https?://|www(?=\.))([-.\w]+)([^ \t\r\n]*)", re.IGNORECASE)
_EMAIL = re.compile(r"([-.\w+]+)@([-\w]+(?:\.[-\w]+)+)")


def _boundary_ok(text: str, start: int) -> bool:
    """Previous character is the start, whitespace or punctuation (ASCII symbols and `_`
    count as punctuation, as in micromark)."""
    if start == 0:
        return True
    prev = text[start - 1]
    if prev.isspace():
        return True
    if prev.isascii():
        return not prev.isalnum()
    return unicodedata.category(prev).startswith("P")


def autolinks(markdown: str) -> list[str]:
    """Texts the Chainlit frontend would turn into links (see module docstring)."""
    text = _ESCAPABLE.sub(r"\1", markdown)
    return [
        m.group(0)
        for rx in (_URL, _EMAIL)
        for m in rx.finditer(text)
        if _boundary_ok(text, m.start())
    ]


__all__ = ["autolinks"]
