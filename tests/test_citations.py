"""Citation parsing and source labelling (``mlsec_planner.verification.citations``)."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

import pytest

from mlsec_planner.models import Chunk
from mlsec_planner.verification.citations import (
    author_year_label,
    make_excerpt,
    make_sources,
    parse_citations,
    surname,
)

# --------------------------------------------------------------------------- helpers


def _chunk(
    cid: str,
    text: str = "",
    *,
    authors: Sequence[str] = ("Reza Shokri", "Marco Stronati", "Congzheng Song"),
    year: int | None = 2017,
    title: str = "Membership Inference Attacks against Machine Learning Models",
    section: str | None = "Introduction",
) -> Chunk:
    text = text or f"text of {cid}"
    return Chunk(
        id=cid,
        arxiv_id=cid.split(":")[0],
        title=title,
        authors=list(authors),
        year=year,
        section=section,
        text=text,
        char_start=0,
        char_end=len(text),
    )


SHOKRI = _chunk("1610.05820:0:0", "Shadow models train an attack model for membership inference.")
SHOKRI_2 = _chunk("1610.05820:3:0", "We evaluate on Purchase-100 and Texas hospital data.")
LIRA = _chunk(
    "2112.03570:1:0",
    "The likelihood ratio attack (LiRA) compares the target loss to Gaussians fitted to "
    "losses of IN and OUT shadow models and is evaluated by TPR at low FPR.",
    authors=["Nicholas Carlini", "Steve Chien", "Milad Nasr", "Shuang Song"],
    year=2022,
    title="Membership Inference Attacks From First Principles",
    section="Our Attack",
)


def _sources() -> list[Any]:
    return make_sources([SHOKRI, LIRA, SHOKRI_2])


# --------------------------------------------------------------------------- labels


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Reza Shokri", "Shokri"),
        ("Shokri, Reza", "Shokri"),
        ("Martin Luther King Jr.", "King"),
        ("Florian Tramèr", "Tramèr"),
    ],
)
def test_surname(name: str, expected: str) -> None:
    assert surname(name) == expected


def test_author_year_label_forms() -> None:
    assert author_year_label(["Reza Shokri"], 2017, "x") == "Shokri 2017"
    assert author_year_label(["Reza Shokri", "Vitaly Shmatikov"], 2017, "x") == (
        "Shokri and Shmatikov 2017"
    )
    assert author_year_label(SHOKRI.authors, 2017, "x") == "Shokri et al. 2017"
    assert author_year_label([], None, "arXiv:1234.5678") == "arXiv:1234.5678 n.d."


def test_make_sources_numbers_and_disambiguates() -> None:
    other = _chunk("2101.00001:0:0", authors=["Reza Shokri", "A B", "C D"], year=2017)
    sources = make_sources([SHOKRI, other, SHOKRI_2, LIRA])
    assert [s.number for s in sources] == [1, 2, 3, 4]
    assert [s.label for s in sources] == [
        "Shokri et al. 2017a",
        "Shokri et al. 2017b",
        "Shokri et al. 2017a",  # same paper, same label
        "Carlini et al. 2022",
    ]


def test_make_excerpt_cuts_at_word_boundary() -> None:
    assert make_excerpt("a  short\ntext", 50) == "a short text"
    ex = make_excerpt("alpha beta gamma delta", 13)
    assert ex == "alpha beta…"


# --------------------------------------------------------------------------- marker parsing


def test_parse_single_and_adjacent_markers() -> None:
    raw = (
        "Shadow models train attack models [1]. "
        "LiRA uses per-example Gaussians [2]. "
        "Both are evaluated on several datasets [1][3][2]."
    )
    p = parse_citations(raw, _sources(), excerpt_chars=40)
    assert not p.errors
    assert [c.number for c in p.citations] == [1, 2, 3]  # order of first use
    assert p.raw_text == raw
    assert "attack models (Shokri et al. 2017 [1])." in p.text
    assert "Gaussians (Carlini et al. 2022 [2])." in p.text
    # Adjacent markers of the same paper are grouped under one label.
    assert "datasets (Shokri et al. 2017 [1][3]; Carlini et al. 2022 [2])." in p.text

    lira = p.citations[1]
    assert lira.chunk_id == "2112.03570:1:0"
    assert lira.arxiv_id == "2112.03570"
    assert lira.label == "Carlini et al. 2022"
    assert lira.section == "Our Attack"
    assert lira.url == "https://arxiv.org/abs/2112.03570"
    assert lira.excerpt.startswith("The likelihood ratio attack") and len(lira.excerpt) <= 41


def test_parse_comma_lists_and_missing_space() -> None:
    p = parse_citations("Claim.[1, 2] Next.", _sources())
    assert [c.number for c in p.citations] == [1, 2]
    assert p.raw_text == "Claim.[1][2] Next."
    assert p.text == "Claim. (Shokri et al. 2017 [1]; Carlini et al. 2022 [2]) Next."


def test_parse_ignores_non_citation_brackets() -> None:
    raw = "Scores lie in [0, 1] and x[0] is the first entry [2]."
    p = parse_citations(raw, _sources())
    assert not p.errors
    assert "[0, 1]" in p.text and "x[0]" in p.text
    assert [c.number for c in p.citations] == [2]


def test_invalid_markers_are_removed_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    raw = "Valid claim [1][7]. Invented claim [9]. Duplicate [2][2]."
    with caplog.at_level(logging.WARNING, logger="mlsec_planner.verification.citations"):
        p = parse_citations(raw, _sources())
    assert [e.number for e in p.errors] == [7, 9]
    assert all("3 sources" in e.reason for e in p.errors)
    assert p.raw_text == "Valid claim [1]. Invented claim. Duplicate [2]."
    assert "[7]" not in p.text and "[9]" not in p.text
    assert "Invented claim." in p.text
    assert [c.number for c in p.citations] == [1, 2]
    assert sum("Citation error" in r.message for r in caplog.records) == 2


def test_parse_without_markers_has_no_citations() -> None:
    p = parse_citations("This question is outside my scope.", _sources())
    assert p.citations == [] and p.errors == []
    assert p.text == "This question is outside my scope."


def test_tool_markers_validated_and_grouped() -> None:
    from mlsec_planner.models import ToolEvidence, ToolResult

    tools = [
        ToolEvidence(
            number=i,
            name="dp_accountant",
            result=ToolResult(ok=True, data={}, source="dp_accounting"),
        )
        for i in (1, 2)
    ]
    p = parse_citations(
        "RDP and PLD differ [T1][T2]. Made up [T7]. LiRA [2].", _sources(), tools=tools
    )
    assert p.raw_text == "RDP and PLD differ [T1][T2]. Made up. LiRA [2]."
    assert "differ (dp_accountant [T1][T2])." in p.text and "[T7]" not in p.text
    assert [c.number for c in p.tool_citations] == [1, 2]
    assert [e.marker for e in p.errors] == ["[T7]"]
