"""Prompt validation at graph build (D39). The parametrized test reads the shipped files, only
to check their placeholders against the code's; it asserts nothing about their wording."""

from __future__ import annotations

from pathlib import Path

import pytest

from mlsec_planner.agent.planner.prompt_check import (
    PROMPT_PLACEHOLDERS,
    SYSTEM_PROMPTS,
    validate_prompts,
)
from mlsec_planner.agent.planner.prompt_files import PROMPTS_DIR, PromptFiles
from mlsec_planner.config import ConfigError

SECRET = "SECRET-PROMPT-BODY"


def test_every_shipped_prompt_file_is_validated() -> None:
    """File names only: a new prompt file must be added to SYSTEM_PROMPTS or
    PROMPT_PLACEHOLDERS, so it cannot skip validation."""
    stems = {p.stem for p in PROMPTS_DIR.glob("*.md")}
    assert stems == set(SYSTEM_PROMPTS) | PROMPT_PLACEHOLDERS.keys()


@pytest.mark.parametrize("name", sorted(PROMPT_PLACEHOLDERS))
def test_shipped_template_renders_with_dummy_values(name: str) -> None:
    values = {k: f"<{k}>" for k in PROMPT_PLACEHOLDERS[name]}
    out = PromptFiles().render(name, **values)
    assert all(f"<{k}>" in out for k in values)  # every placeholder in the file got filled


@pytest.mark.parametrize("name", SYSTEM_PROMPTS)
def test_shipped_system_prompt_loads(name: str) -> None:
    assert PromptFiles().load(name)


def test_shipped_prompts_validate() -> None:
    validate_prompts()


def _copy(tmp_path: Path) -> PromptFiles:
    for name in (*SYSTEM_PROMPTS, *PROMPT_PLACEHOLDERS):
        body = " ".join("{" + k + "}" for k in sorted(PROMPT_PLACEHOLDERS.get(name, ()))) or "x"
        (tmp_path / f"{name}.md").write_text(f"{SECRET} {body}", encoding="utf-8")
    return PromptFiles(tmp_path)


def test_fixture_set_is_valid(tmp_path: Path) -> None:
    validate_prompts(_copy(tmp_path))


def test_missing_file_names_the_file(tmp_path: Path) -> None:
    pf = _copy(tmp_path)
    (tmp_path / "judge.md").unlink()
    with pytest.raises(ConfigError, match=r"judge\.md"):
        validate_prompts(pf)


def test_unknown_placeholder(tmp_path: Path) -> None:
    pf = _copy(tmp_path)
    p = tmp_path / "worker_user.md"
    p.write_text(p.read_text() + " {extra}", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"worker_user\.md.*unknown.*extra") as e:
        validate_prompts(pf)
    assert SECRET not in str(e.value)


def test_missing_placeholder(tmp_path: Path) -> None:
    pf = _copy(tmp_path)
    (tmp_path / "judge_retry.md").write_text(f"{SECRET} nothing", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"judge_retry\.md.*missing.*problems") as e:
        validate_prompts(pf)
    assert SECRET not in str(e.value)
