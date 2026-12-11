"""The one quote check shared by the judge node, the critic re-check and the replay script.

Length rules first, then verbatim match (contracts.quote_matches). The contract only bounds
a quote to 1..1000 characters (sanity); the 20/500 rules live here.
"""

from __future__ import annotations

from collections.abc import Callable

from mlsec_planner.contracts import quote_matches

# Values owned by Chris, 2026-12-11. Length = len() of the raw quote string.
QUOTE_MIN_CHARS = 20
QUOTE_MAX_CHARS = 500

REASON_TOO_SHORT = f"shorter than {QUOTE_MIN_CHARS} characters"
REASON_TOO_LONG = f"longer than {QUOTE_MAX_CHARS} characters"
REASON_NOT_VERBATIM = "not found verbatim"


def quote_failure_reason(
    quote: str,
    passage_text: str,
    matcher: Callable[[str, str], bool] = quote_matches,
) -> str | None:
    """Why the quote fails, or None if it is valid for this passage text."""
    if len(quote) > QUOTE_MAX_CHARS:
        return REASON_TOO_LONG
    if len(quote) < QUOTE_MIN_CHARS:
        return REASON_TOO_SHORT
    if not matcher(quote, passage_text):
        return REASON_NOT_VERBATIM
    return None
