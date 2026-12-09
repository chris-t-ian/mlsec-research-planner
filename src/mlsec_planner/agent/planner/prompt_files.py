"""Load the planner graph's system prompts from `prompts/<name>.md` (owned by Chris).

A file whose first line is DRAFT_MARKER is a placeholder stub; it still loads, with a
warning, so the graph runs end to end before the real prompts exist.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
DRAFT_MARKER = "DRAFT: Chris replaces this"


def prompt_path(name: str) -> Path:
    return PROMPTS_DIR / f"{name}.md"


def is_draft(text: str) -> bool:
    return text.startswith(DRAFT_MARKER)


def load_prompt(name: str) -> str:
    """Text of `prompts/<name>.md`. Raises FileNotFoundError if it is missing."""
    text = prompt_path(name).read_text(encoding="utf-8")
    if is_draft(text):
        logger.warning("prompt %r is still a DRAFT stub", name)
    return text
