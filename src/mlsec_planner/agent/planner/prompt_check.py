"""Startup check of the shipped prompt files (D39).

`PROMPT_PLACEHOLDERS` is what the code passes to `PromptFiles.render` for each user template;
the system prompts are only loaded. `validate_prompts` loads every prompt and renders every
template with dummy values at graph build, so a missing file or a placeholder that the code and
the file disagree on stops the run at startup, not in the middle of it. Errors name the prompt
file, never its contents.
"""

from __future__ import annotations

from collections.abc import Mapping

from mlsec_planner.agent.planner.prompt_files import _PLACEHOLDER, PromptFiles
from mlsec_planner.config import ConfigError

SYSTEM_PROMPTS: tuple[str, ...] = (
    "planner",
    "worker",
    "judge",
    "designer",
    "critic_overclaim",
)

# Template name -> the placeholders the code fills (nodes.py, messages.py, overclaim.py).
PROMPT_PLACEHOLDERS: Mapping[str, frozenset[str]] = {
    "planner_user": frozenset({"idea", "prior_work"}),
    "planner_prior_work": frozenset({"verdict", "blocks"}),
    "worker_user": frozenset({"question", "search_queries"}),
    "judge_user": frozenset({"idea", "sub_questions", "passages"}),
    "judge_retry": frozenset({"problems"}),
    "designer_user": frozenset(
        {
            "idea",
            "topic",
            "template",
            "verdict",
            "open_gaps",
            "closest_work",
            "revision_input",
            "previous_design",
            "design",
        }
    ),
    "critic_overclaim_user": frozenset({"idea", "assessment", "design", "config"}),
}


def validate_prompts(prompts: PromptFiles | None = None) -> None:
    """Load every prompt and render every template with dummy values. ConfigError, naming the
    file, if one is missing, unreadable, or its placeholders differ from the code's."""
    prompts = prompts or PromptFiles()
    for name in SYSTEM_PROMPTS:
        _load(prompts, name)
    for name, expected in PROMPT_PLACEHOLDERS.items():
        found = set(_PLACEHOLDER.findall(_load(prompts, name)))
        unknown, missing = sorted(found - expected), sorted(expected - found)
        if unknown or missing:
            parts = []
            if unknown:
                parts.append("unknown placeholder(s) " + ", ".join(unknown))
            if missing:
                parts.append("missing placeholder(s) " + ", ".join(missing))
            raise ConfigError(f"Prompt file {name}.md is invalid: {'; '.join(parts)}.")
        try:
            prompts.render(name, **{k: f"<{k}>" for k in expected})
        except ValueError as exc:  # defensive: the comparison above should catch it
            raise ConfigError(f"Prompt file {name}.md cannot be rendered.") from exc


def _load(prompts: PromptFiles, name: str) -> str:
    try:
        return prompts.load(name)
    except OSError as exc:
        raise ConfigError(f"Prompt file {name}.md is missing or unreadable.") from exc
