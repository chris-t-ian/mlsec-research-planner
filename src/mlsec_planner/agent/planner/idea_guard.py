"""Core guard for the user's research idea (Q1, approved 2026-12-14).

`prepare_idea` runs security.input_validation.validate_input with the configured limits
(settings.limits.max_question_chars, settings.security.max_token_chars) and returns the
normalized idea (NFKC, control and invisible characters removed) or raises IdeaRejected with
a friendly reason. `planner_node` applies the same function again as defence in depth, so
text that skipped the caller's check still never reaches an LLM unnormalized or over-long.

No injection detection here on purpose: ideas about prompt injection are legitimate input.
"""

from __future__ import annotations

from mlsec_planner.config import Settings
from mlsec_planner.security.input_validation import validate_input


class IdeaRejected(ValueError):
    """The idea failed validation. ``str(exc)`` is the friendly reason, safe to show."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def prepare_idea(idea: str, settings: Settings) -> str:
    """Normalized idea (whitespace runs collapsed to one space, ends stripped), or raise
    IdeaRejected."""
    max_chars = settings.limits.max_question_chars
    max_token = settings.security.max_token_chars
    res = validate_input(idea, max_chars, max_token)
    if res.ok:
        # one canonical single-line form (pasted line breaks and indentation must not change
        # the planner request, hence the replay key); validate_input itself is untouched
        return " ".join(res.text.split())
    if not isinstance(idea, str):
        raise IdeaRejected("Please enter your idea as text.")
    if not res.text:
        raise IdeaRejected("Please enter your research idea.")
    if len(res.text) > max_chars:
        raise IdeaRejected(
            f"Your idea is too long ({len(res.text)} characters; the limit is {max_chars}). "
            "Please shorten it."
        )
    raise IdeaRejected(
        "Your idea contains a very long unbroken string. "
        f"Please remove it or split it up (max {max_token} characters per word)."
    )


__all__ = ["IdeaRejected", "prepare_idea"]
