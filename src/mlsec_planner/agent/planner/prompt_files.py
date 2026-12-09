"""Load the planner graph's system prompts from `prompts/<name>.md` (owned by Chris).

A file whose first line is DRAFT_MARKER is a placeholder stub; it still loads, with a
warning, so the graph runs end to end before the real prompts exist. The marker line itself
is never sent to a model.

User-message templates (`*_user.md`, ...) hold the human-readable labels and `{name}`
placeholders. Spotlight delimiters, boundaries and escaping are code (spotlight.py) and are
passed in as placeholder values.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
DRAFT_MARKER = "DRAFT: Chris replaces this"


def prompt_path(name: str) -> Path:
    return PROMPTS_DIR / f"{name}.md"


def is_draft(text: str) -> bool:
    return text.startswith(DRAFT_MARKER)


def load_prompt(name: str) -> str:
    """Text of `prompts/<name>.md` without a DRAFT marker line. FileNotFoundError if missing."""
    text = prompt_path(name).read_text(encoding="utf-8")
    if is_draft(text):
        logger.warning("prompt %r is still a DRAFT stub", name)
        text = text.split("\n", 1)[1] if "\n" in text else ""
    return text.strip()


_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


def render_prompt(name: str, **values: str) -> str:
    """`prompts/<name>.md` with every `{key}` replaced by values[key], in one pass (a value
    containing `{...}` is never expanded again). Other braces are left as they are.
    ValueError if the template lacks a placeholder for one of `values`: a dropped
    placeholder would silently drop content from the prompt.
    """
    template = load_prompt(name)
    missing = [k for k in values if "{" + k + "}" not in template]
    if missing:
        raise ValueError(f"prompt {name!r} has no placeholder for: {', '.join(missing)}")

    def sub(m: re.Match[str]) -> str:
        return values.get(m.group(1), m.group(0))

    return _PLACEHOLDER.sub(sub, template).strip()
