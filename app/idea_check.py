"""Input check of the idea before a run starts (pure: no chainlit, no plotly).

Calls the core ``prepare_idea`` (idea_guard) with the limits of config/settings.yaml and turns
``IdeaRejected`` into a friendly message. This is the single place where the app prepares
text for the planner: the idea, the Gate 1 refined idea and the Gate 2 feedback.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from mlsec_planner.agent.planner.idea_guard import IdeaRejected, prepare_idea
from mlsec_planner.config import Settings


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


def check_idea(idea: str, settings: Settings, noun: str = "idea") -> IdeaCheck:
    """``noun`` is the word used in the friendly message ("idea", "feedback")."""
    try:
        return IdeaCheck(True, prepare_idea(idea, settings), None)
    except IdeaRejected as exc:
        return IdeaCheck(False, "", reword(exc.reason).replace("idea", noun))
