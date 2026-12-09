"""Paper-id normalisation (tools.sources.ids). Ids are visibly fake."""

from __future__ import annotations

import re

import pytest

from mlsec_planner.contracts import PAPER_ID_RE
from mlsec_planner.tools.sources.ids import (
    arxiv_paper_id,
    doi_paper_id,
    local_paper_id,
    normalize_paper_id,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("9999.00001", "arxiv:9999.00001"),
        ("9999.00001v3", "arxiv:9999.00001"),
        ("arXiv:9999.0001v1", "arxiv:9999.0001"),
        ("arxiv:9999.00001v12", "arxiv:9999.00001"),
        ("https://arxiv.org/abs/9999.00001v2", "arxiv:9999.00001"),
        ("http://export.arxiv.org/abs/9999.00001v2", "arxiv:9999.00001"),
        ("https://arxiv.org/pdf/9999.00001v2.pdf", "arxiv:9999.00001"),
        ("cs/9999001v2", "arxiv:cs/9999001"),
        ("math.GT/9999001", "arxiv:math.GT/9999001"),
        ("not an id", None),
        ("10.9999/x", None),
    ],
)
def test_arxiv_paper_id(raw: str, expected: str | None) -> None:
    assert arxiv_paper_id(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("10.9999/Test-A", "doi:10.9999/test-a"),
        ("https://doi.org/10.9999/TEST-A", "doi:10.9999/test-a"),
        ("doi:10.9999/x.Y", "doi:10.9999/x.y"),
        ("9999.00001", None),
    ],
)
def test_doi_paper_id(raw: str, expected: str | None) -> None:
    assert doi_paper_id(raw) == expected


def test_local_paper_id() -> None:
    assert local_paper_id("Fake Author 2026 (ICLR)") == "local:fake_author_2026_iclr"
    assert local_paper_id("  !!  ") is None


@pytest.mark.parametrize(
    ("pid", "expected"),
    [
        ("arxiv:9999.00001v2", "arxiv:9999.00001"),
        ("doi:10.9999/ABC", "doi:10.9999/abc"),
        ("s2:" + "b" * 40, "s2:" + "b" * 40),
        ("openalex:W9999001", "openalex:W9999001"),
        ("local:paper_a", "local:paper_a"),
    ],
)
def test_normalize_paper_id(pid: str, expected: str) -> None:
    assert normalize_paper_id(pid) == expected
    assert re.match(PAPER_ID_RE, expected)
