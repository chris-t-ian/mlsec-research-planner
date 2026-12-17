"""Wording guard: the UI never calls an idea "novel" and never shows the old product name.

Scope: every string constant in app/*.py except docstrings (module, class, function), plus
chainlit.md, .chainlit/config.toml and the logos in public/. The check is the whole word
"novel" (case-insensitive): "novelty" (the noun of "novelty verdict" and the "Judging novelty"
step) is allowed. This file is the only place that spells the word out, so it is not scanned.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"
NOVEL = re.compile(r"\bnovel\b", re.IGNORECASE)
OLD_NAME = re.compile(r"ML Privacy|Research Assistant", re.IGNORECASE)


def _docstring_nodes(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def fixed_strings() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for path in sorted(APP.glob("*.py")):
        tree = ast.parse(path.read_text())
        skip = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in skip
            ):
                out.append((path.name, node.value))
    return out


def test_scan_finds_strings() -> None:
    assert len(fixed_strings()) > 100  # guards against a scan that silently sees nothing


def test_no_fixed_string_in_app_says_novel() -> None:
    bad = [(f, s[:60]) for f, s in fixed_strings() if NOVEL.search(s)]
    assert bad == []


def test_guard_matches_the_word_but_not_novelty() -> None:
    assert NOVEL.search("This idea is Novel.") and NOVEL.search("a novel attack")
    assert not NOVEL.search("novelty verdict") and not NOVEL.search("Judging novelty")


def test_text_files_have_no_novel_and_no_old_name() -> None:
    files = [
        ROOT / "chainlit.md",
        ROOT / ".chainlit" / "config.toml",
        *(ROOT / "public").glob("*.svg"),
    ]
    for path in files:
        text = path.read_text()
        assert not NOVEL.search(text), path
        assert not OLD_NAME.search(text), path
    for _, s in fixed_strings():
        assert not OLD_NAME.search(s), s[:60]


def test_readme_title_and_verdict_forms() -> None:
    text = (ROOT / "chainlit.md").read_text()
    assert text.startswith("# MLsec Research Planner")
    assert '"no prior work found among N' in text.replace("\n", " ").replace("  ", " ")
    assert "Nothing is executed" in text and "untrusted data" in text
