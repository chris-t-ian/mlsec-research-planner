"""dedupe(): decides N in "N papers judged". Ids are visibly fake (9999.xxxxx, 10.9999/...)."""

from __future__ import annotations

import logging
from typing import Any

import contract_factories as f
import pytest
from pydantic import ValidationError

from mlsec_planner.contracts import LiteratureFindings, PaperRef, Passage, Source
from mlsec_planner.tools.sources.dedupe import dedupe

ARXIV = "arxiv:9999.00001"
ARXIV_2 = "arxiv:9999.00002"
DOI = "doi:10.9999/test-a"
S2 = "s2:" + "a" * 40
OA = "openalex:W9999001"


def ref(paper_id: str, *alt: str, via: Source = Source.SEMANTIC_SCHOLAR, **over: Any) -> PaperRef:
    data: dict[str, Any] = {
        "paper_id": paper_id,
        "alt_ids": list(alt),
        "title": f"Title {paper_id}",
        "found_via": [via],
    }
    return PaperRef(**(data | over))


def psg(passage_id: str, paper_id: str, text: str = "Some passage text.", **over: Any) -> Passage:
    return f.passage(passage_id=passage_id, paper_id=paper_id, text=text, **over)


def finding(papers: list[PaperRef], passages: list[Passage] | None = None, **over: Any) -> Any:
    return f.findings(papers=papers, passages=passages or [], **over)


def test_empty_input() -> None:
    assert dedupe([]) == ([], [])
    assert dedupe([finding([]), finding([])]) == ([], [])


def test_same_paper_via_arxiv_and_doi_merges_to_arxiv() -> None:
    local = ref(ARXIV, via=Source.LOCAL_KB, in_local_kb=True, authors=["A. Local"])
    s2 = ref(DOI, ARXIV, S2, via=Source.SEMANTIC_SCHOLAR, venue="Venue X", year=2024)
    papers, _ = dedupe([finding([s2]), finding([local])])
    assert len(papers) == 1
    p = papers[0]
    assert p.paper_id == ARXIV
    assert p.alt_ids == [DOI, S2]
    assert p.found_via == [Source.LOCAL_KB, Source.SEMANTIC_SCHOLAR]  # Source order
    assert p.in_local_kb is True
    assert p.title == f"Title {DOI}"  # first record
    assert p.authors == ["A. Local"]  # first non-empty
    assert (p.venue, p.year) == ("Venue X", 2024)


def test_arxiv_and_doi_without_a_record_linking_them_stay_separate() -> None:
    papers, _ = dedupe([finding([ref(ARXIV), ref(DOI)])])
    assert [p.paper_id for p in papers] == [ARXIV, DOI]


def test_versioned_arxiv_ids_cannot_enter_a_paper_ref() -> None:
    # The contract only admits versionless ids; clients normalise (tools.sources.ids).
    with pytest.raises(ValidationError):
        ref("arxiv:9999.00001v2")


def test_doi_case_is_normalised() -> None:
    papers, passages = dedupe(
        [
            finding(
                [ref("doi:10.9999/Test-A")],
                [psg("doi:10.9999/Test-A#abstract", "doi:10.9999/Test-A")],
            ),
            finding([ref("doi:10.9999/TEST-a", via=Source.OPENALEX)]),
        ]
    )
    assert [p.paper_id for p in papers] == [DOI]
    assert papers[0].alt_ids == []
    assert papers[0].found_via == [Source.SEMANTIC_SCHOLAR, Source.OPENALEX]
    assert passages[0].paper_id == DOI
    assert passages[0].passage_id == "doi:10.9999/Test-A#abstract"  # unchanged


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (1, 2, 0)])
def test_grouping_is_transitive(order: tuple[int, int, int]) -> None:
    a = ref(ARXIV, DOI)
    b = ref(DOI, S2)
    c = ref(S2, via=Source.OPENALEX)
    recs = [a, b, c]
    papers, _ = dedupe([finding([recs[i]]) for i in order])
    assert len(papers) == 1
    assert papers[0].paper_id == ARXIV
    assert sorted(papers[0].alt_ids) == sorted([DOI, S2])
    assert papers[0].found_via == [Source.SEMANTIC_SCHOLAR, Source.OPENALEX]


def test_canonical_preference_order() -> None:
    papers, _ = dedupe([finding([ref(OA, S2), ref(S2, DOI), ref(DOI, "local:paper_x")])])
    assert papers[0].paper_id == DOI
    assert papers[0].alt_ids == [OA, S2, "local:paper_x"]


def test_two_arxiv_ids_in_one_group_first_seen_wins() -> None:
    papers, _ = dedupe([finding([ref(ARXIV_2, DOI), ref(ARXIV, DOI)])])
    assert papers[0].paper_id == ARXIV_2
    assert papers[0].alt_ids == [DOI, ARXIV]


def test_passages_dedupe_by_id_only_and_are_repointed() -> None:
    first = psg(f"{DOI}#abstract", DOI, text="Abstract as S2 returned it.")
    dup = psg(f"{DOI}#abstract", DOI, text="A different text under the same id.")
    same_text = psg(f"{ARXIV}#abstract", ARXIV, text="Abstract as S2 returned it.")
    papers, passages = dedupe(
        [finding([ref(DOI, ARXIV)], [first, dup]), finding([ref(ARXIV)], [same_text])]
    )
    assert [p.paper_id for p in papers] == [ARXIV]
    assert [p.passage_id for p in passages] == [f"{DOI}#abstract", f"{ARXIV}#abstract"]
    assert passages[0].text == "Abstract as S2 returned it."  # first occurrence, unaltered
    assert passages[0].paper_id == ARXIV  # re-pointed
    assert passages[0].model_dump(exclude={"paper_id"}) == first.model_dump(exclude={"paper_id"})
    assert passages[1] == same_text  # already canonical: the same object content


def test_every_passage_points_at_a_returned_paper() -> None:
    papers, passages = dedupe(
        [
            finding([ref(S2, DOI)], [psg(f"{S2}#abstract", S2)]),
            finding([ref(ARXIV, DOI)], [psg(f"{ARXIV}#3:1", ARXIV)]),
        ]
    )
    ids = {p.paper_id for p in papers}
    assert all(p.paper_id in ids for p in passages)


def test_orphan_passage_is_kept_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        _, passages = dedupe(
            [finding([], [psg("doi:10.9999/ORPHAN#abstract", "doi:10.9999/ORPHAN")])]
        )
    assert passages[0].paper_id == "doi:10.9999/orphan"
    assert "unknown paper" in caplog.text


def test_output_order_is_first_appearance_and_deterministic() -> None:
    findings: list[LiteratureFindings] = [
        finding([ref(DOI), ref(OA)], [psg(f"{OA}#abstract", OA), psg(f"{DOI}#abstract", DOI)]),
        finding(
            [ref(S2), ref(ARXIV, DOI)],
            [psg(f"{S2}#abstract", S2), psg(f"{OA}#abstract", OA)],
            round=1,
        ),
    ]
    papers, passages = dedupe(findings)
    assert [p.paper_id for p in papers] == [ARXIV, OA, S2]  # DOI group first, canonical arxiv
    assert [p.passage_id for p in passages] == [
        f"{OA}#abstract",
        f"{DOI}#abstract",
        f"{S2}#abstract",
    ]
    assert dedupe(findings) == (papers, passages)


def test_counts_across_workers_and_rounds() -> None:
    findings = [
        finding([ref(ARXIV), ref(DOI)], sub_question_id="q1"),
        finding([ref(ARXIV)], sub_question_id="q2"),
        finding([ref(DOI, ARXIV_2)], sub_question_id="q1", round=1),
    ]
    papers, _ = dedupe(findings)
    assert [p.paper_id for p in papers] == [ARXIV, ARXIV_2]
