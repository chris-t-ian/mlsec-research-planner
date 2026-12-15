"""Target terms of a plan must come from the user's idea text, never from retrieved text.

The planner sees earlier results on a pivot, so its `target_terms` are filtered here: a term
is kept only if it occurs in the idea the plan was made from (NFKC, casefold, whitespace
collapsed, whole-token match). These terms later become search arguments.
"""

from __future__ import annotations

import re
import unicodedata

_WS = re.compile(r"\s+")


def normalize(text: str) -> str:
    return _WS.sub(" ", unicodedata.normalize("NFKC", text).casefold()).strip()


def occurs_in(term: str, idea: str) -> bool:
    """Whole-token match: "adult" is in "Adult?" but not in "Adulthood"."""
    t = normalize(term)
    if not t:
        return False
    return re.search(rf"(?<!\w){re.escape(t)}(?!\w)", normalize(idea)) is not None


def filter_target_terms(terms: list[str], idea: str) -> tuple[list[str], list[str]]:
    """(kept, dropped); order kept, duplicates (after normalisation) removed."""
    kept: list[str] = []
    dropped: list[str] = []
    seen: set[str] = set()
    for term in terms:
        key = normalize(term)
        if key in seen:
            continue
        seen.add(key)
        (kept if occurs_in(term, idea) else dropped).append(term)
    return kept, dropped
