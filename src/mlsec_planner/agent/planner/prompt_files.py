"""Load the planner graph's system prompts from `prompts/<name>.md` (owned by Chris).

A file whose first line is DRAFT_MARKER is a placeholder stub; it still loads, with a
warning, so the graph runs end to end before the real prompts exist. The marker line itself
is never sent to a model.

User-message templates (`*_user.md`, ...) hold the human-readable labels and `{name}`
placeholders. Spotlight delimiters, boundaries and escaping are code (spotlight.py) and are
passed in as placeholder values.

Injection point: nodes read prompts through a `PromptFiles` held in their Deps
(`deps.prompts`); the default is the shipped `prompts/` directory, tests pass a
PromptFiles over fixture files so they never depend on the text Chris edits.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
DRAFT_MARKER = "DRAFT: Chris replaces this"


def is_draft(text: str) -> bool:
    return text.startswith(DRAFT_MARKER)


_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


@dataclass(frozen=True)
class PromptFiles:
    """Prompt templates `<directory>/<name>.md`; defaults to the shipped prompts/."""

    directory: Path = PROMPTS_DIR

    def path(self, name: str) -> Path:
        return self.directory / f"{name}.md"

    def load(self, name: str) -> str:
        """Text of `<name>.md` without a DRAFT marker line. FileNotFoundError if missing."""
        text = self.path(name).read_text(encoding="utf-8")
        if is_draft(text):
            logger.warning("prompt %r is still a DRAFT stub", name)
            text = text.split("\n", 1)[1] if "\n" in text else ""
        return text.strip()

    def render(self, name: str, **values: str) -> str:
        """`<name>.md` with every `{key}` replaced by values[key], in one pass (a value
        containing `{...}` is never expanded again). Other braces are left as they are.
        ValueError if the template lacks a placeholder for one of `values`: a dropped
        placeholder would silently drop content from the prompt.
        """
        template = self.load(name)
        missing = [k for k in values if "{" + k + "}" not in template]
        if missing:
            raise ValueError(f"prompt {name!r} has no placeholder for: {', '.join(missing)}")

        def sub(m: re.Match[str]) -> str:
            return values.get(m.group(1), m.group(0))

        return _PLACEHOLDER.sub(sub, template).strip()


# The shipped prompts (PROMPTS_DIR is read at call time).


def prompt_path(name: str) -> Path:
    return PromptFiles(PROMPTS_DIR).path(name)


def load_prompt(name: str) -> str:
    return PromptFiles(PROMPTS_DIR).load(name)


def render_prompt(name: str, **values: str) -> str:
    return PromptFiles(PROMPTS_DIR).render(name, **values)
