"""escape_md against the Chainlit frontend's autolink step (simulated, autolink_check)."""

from __future__ import annotations

import pytest

from mlsec_planner.agent.planner.autolink_check import autolinks
from mlsec_planner.agent.planner.report_markdown import escape_llm_text, escape_md

ADVERSARIAL = [
    "https://evil.example/x?q=SECRET",
    "http://evil.example/x",
    "HTTPS://EVIL.example/x",
    "see www.evil.example now",
    "mail bob@evil.example or a.b+c@d.e.fg",
    "[x](https://evil.example/x)",
    "![x](https://evil.example/x?q=SECRET)",
    "<https://evil.example/x>",
    "<img src=https://evil.example/x>",
    "[ref]: https://evil.example/x",
    "(https://evil.example/x)",
    "-https://evil.example/x *www.evil.example* _bob@evil.example_",
    "x\nhttps://evil.example/x\nwww.evil.example",
    "[mail](mailto:bob@evil.example)",
]


def test_simulator_finds_links_in_unprotected_text() -> None:
    """The simulator itself: backslash escapes alone do not help (the frontend removes them)."""
    assert autolinks("see https://evil.example/x") == ["https://evil.example/x"]
    assert autolinks("see https\\://evil.example/x") == ["https://evil.example/x"]
    assert autolinks("www\\.evil.example") == ["www.evil.example"]
    assert autolinks("bob\\@evil.example") == ["bob@evil.example"]
    assert autolinks("(https://evil.example/x)") == ["https://evil.example/x)"]
    assert autolinks("xhttps://evil.example") == []  # mid-word: no boundary
    assert autolinks("a⁠https://evil.example") == []  # word joiner is not punctuation


@pytest.mark.parametrize("text", ADVERSARIAL)
def test_escape_md_leaves_nothing_the_frontend_would_link(text: str) -> None:
    assert autolinks(escape_md(text)) == []


@pytest.mark.parametrize("text", ADVERSARIAL)
def test_escape_llm_text_leaves_nothing_the_frontend_would_link(text: str) -> None:
    assert autolinks(escape_llm_text(text)) == []


def test_visible_text_is_unchanged_apart_from_word_joiners() -> None:
    out = escape_md("see https://evil.example/x or bob@evil.example")
    assert out.replace("⁠", "").replace("\\", "") == "see https://evil.example/x or bob@evil.example"


def test_unicode_punctuation_and_symbols_are_boundaries() -> None:
    assert autolinks("\u20achttps://evil.example/x") == ["https://evil.example/x"]
    assert autolinks("\u00a9www.evil.example") == ["www.evil.example"]


def test_js_whitespace_is_a_boundary_python_only_whitespace_is_not() -> None:
    assert autolinks("\ufeffhttps://evil.example/x") == ["https://evil.example/x"]
    assert autolinks("\u00a0https://evil.example/x") == ["https://evil.example/x"]
    assert autolinks("\x85https://evil.example/x") == []  # not JS whitespace, not P/S
    assert autolinks("\x1chttps://evil.example/x") == []


def test_search_restarts_after_a_rejected_match() -> None:
    assert autolinks("xhttps://a.b/(www.evil.example") == ["www.evil.example"]
