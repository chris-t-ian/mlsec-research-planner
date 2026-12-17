"""One-line milestones of the chat (pure: no chainlit, no plotly).

Fixed wording plus typed values only (counts, the verdict head from ``verdict_head``, which
escapes it). Shown in the user and in the developer view.
"""

from __future__ import annotations

PLAN_APPROVED = "Plan approved. Searching the literature."
IDEA_REFINED = "Idea refined. Planning again."
DESIGN_ANYWAY = "You chose: design anyway."
EXPERIMENT_APPROVED = "Experiment plan approved."


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def search_finished(rounds: int, papers: int | None) -> str:
    parts = [_plural(rounds, "round")]
    if papers is not None:
        parts.append(_plural(papers, "paper"))
    return "Search finished: " + ", ".join(parts) + "."


def verdict_line(head: str) -> str:
    """``head`` is already escaped (``verdict_head``) or a whitelisted judge head."""
    return f"Verdict: {head.rstrip('.')}."


def sent_back(revision: int, total: int) -> str:
    return f"Sent back to the designer (revision {revision} of {total})."
