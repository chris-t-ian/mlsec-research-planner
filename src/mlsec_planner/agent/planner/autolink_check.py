"""Simulation of the Chainlit frontend's GFM autolink step (tests only).

Not a runtime check: the email regex backtracks quadratically on very long input.

Chainlit 2.12.0 (remark-gfm) removes markdown backslash escapes first and then runs two
find-and-replace regexes over the text, but only when the character before the match is the
start of the text, whitespace or punctuation:

* ``(https?://|www(?=\\.))([-.\\w]+)([^ \\t\\r\\n]*)`` (case-insensitive)
* ``([-.\\w+]+)@([-\\w]+(?:\\.[-\\w]+)+)``

So ``https\\://evil/x`` still becomes a clickable link. ``escape_md`` defeats both by putting
U+2060 WORD JOINER (neither whitespace nor punctuation, not matched by ``\\w``) in front of
every scheme / ``www`` and before every ``@``. `autolinks` returns what the frontend would
link in a markdown string; an empty list means none. Only the mdast find-and-replace transform
is ported, not the micromark parse-time step (backslash escapes block that today).
"""

from __future__ import annotations

import re
import unicodedata

_ESCAPABLE = re.compile(r"\\([!-/:-@\[-`{-~])")
_URL = re.compile(r"(https?://|www(?=\.))([-.\w]+)([^ \t\r\n]*)", re.IGNORECASE)
_EMAIL = re.compile(r"([-.\w+]+)@([-\w]+(?:\.[-\w]+)+)")
# JS /\s/ explicitly (Python str.isspace also accepts \x1c-\x1f and \x85)
_JS_SPACE = frozenset(
    "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007"
    "\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
)


def _boundary_ok(text: str, start: int) -> bool:
    """Previous character is the start, whitespace (JS /\\s/) or punctuation (micromark
    unicodePunctuation: Unicode categories P* and S*; ASCII symbols and `_` included)."""
    if start == 0:
        return True
    prev = text[start - 1]
    if prev in _JS_SPACE:
        return True
    return unicodedata.category(prev)[0] in ("P", "S")


def autolinks(markdown: str) -> list[str]:
    """Texts the Chainlit frontend would turn into links (see module docstring)."""
    text = _ESCAPABLE.sub(r"\1", markdown)
    found: list[str] = []
    for rx in (_URL, _EMAIL):
        pos = 0
        while (m := rx.search(text, pos)) is not None:
            if _boundary_ok(text, m.start()):
                found.append(m.group(0))
                pos = m.end()
            else:  # rejected: restart one character on (mdast-util-find-and-replace)
                pos = m.start() + 1
    return found


__all__ = ["autolinks"]
