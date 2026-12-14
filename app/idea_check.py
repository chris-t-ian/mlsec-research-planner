"""Input check of the idea before a run starts (pure: no chainlit, no plotly).

Uses ``security.input_validation.validate_input`` with the limits of config/settings.yaml
(``limits.max_question_chars``, ``security.max_token_chars``), the same as the old Q&A path.
The core reasons talk about a "question"; the user entered an "idea", so the wording is
adapted here. This is the single place where the app prepares the idea for the planner.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from mlsec_planner.config import Settings
from mlsec_planner.security.input_validation import validate_input


@dataclass(frozen=True)
class IdeaCheck:
    ok: bool
    text: str  # normalized idea (only meaningful when ok)
    message: str | None  # friendly reason (only when not ok)


def reword(reason: str) -> str:
    """The core reason with "question" replaced by "idea"."""
    out = re.sub(r"\ba question\b", "an idea", reason)
    out = re.sub(r"\bYour question\b", "Your idea", out)
    return re.sub(r"\byour question\b", "your idea", out)


def check_idea(idea: str, settings: Settings) -> IdeaCheck:
    res = validate_input(
        idea, settings.limits.max_question_chars, settings.security.max_token_chars
    )
    if not res.ok:
        return IdeaCheck(False, "", reword(res.reason or "Please enter an idea."))
    return IdeaCheck(True, res.text, None)
