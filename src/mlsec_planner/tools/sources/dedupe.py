"""Merge literature findings across workers and rounds.

This function decides N in "N papers judged", so its grouping rules are deliberately simple
and fully deterministic.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from mlsec_planner.contracts import LiteratureFindings, PaperRef, Passage, Source
from mlsec_planner.tools.sources.ids import id_rank, normalize_paper_id

logger = logging.getLogger(__name__)

_SOURCE_ORDER = {s: i for i, s in enumerate(Source)}


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def add(self, x: str) -> None:
        self.parent.setdefault(x, x)

    def find(self, x: str) -> str:
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:  # path compression
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


@dataclass
class _Group:
    records: list[PaperRef] = field(default_factory=list)
    ids: list[str] = field(default_factory=list)  # normalised, in order of first appearance


def _ids_of(paper: PaperRef) -> list[str]:
    return list(dict.fromkeys(normalize_paper_id(p) for p in [paper.paper_id, *paper.alt_ids]))


def _merge(group: _Group) -> PaperRef:
    # Canonical id: best scheme (arxiv > doi > s2 > openalex > local); ties by first appearance.
    canonical = min(group.ids, key=lambda i: (id_rank(i), group.ids.index(i)))
    recs = group.records
    first = recs[0]
    found_via = sorted({s for r in recs for s in r.found_via}, key=_SOURCE_ORDER.__getitem__)
    return PaperRef(
        paper_id=canonical,
        alt_ids=[i for i in group.ids if i != canonical],
        title=first.title,
        authors=next((r.authors for r in recs if r.authors), []),
        year=next((r.year for r in recs if r.year is not None), None),
        venue=next((r.venue for r in recs if r.venue), None),
        url=next((r.url for r in recs if r.url), None),
        found_via=found_via,
        in_local_kb=any(r.in_local_kb for r in recs),
    )


def dedupe(findings: list[LiteratureFindings]) -> tuple[list[PaperRef], list[Passage]]:
    """Merge the papers and passages of several findings.

    Papers: ids are normalised (arXiv without version suffix, DOI lowercased). Two records
    are the same paper if they share any id (paper_id or alt_ids), transitively (union-find).
    A merged paper gets one canonical paper_id (arxiv: > doi: > s2: > openalex: > local:,
    ties by first appearance), all other ids as alt_ids, the union of found_via (in Source
    order), in_local_kb if any record had it, and title from the first record; other
    metadata is the first non-empty value in input order.

    Passages: deduplicated on passage_id only (first occurrence wins), never merged.
    Only paper_id is changed, to the canonical id of the passage's paper; passage_id and text
    stay exactly as retrieved. A passage whose paper is in no finding keeps its (normalised)
    paper_id and is logged.

    Output order is deterministic: papers and passages in order of first appearance, walking
    findings in list order.
    """
    uf = _UnionFind()
    records: list[tuple[PaperRef, list[str]]] = []
    for f in findings:
        for paper in f.papers:
            ids = _ids_of(paper)
            for i in ids:
                uf.add(i)
            for i in ids[1:]:
                uf.union(ids[0], i)
            records.append((paper, ids))

    groups: dict[str, _Group] = {}  # root -> group, insertion order = first appearance
    for paper, ids in records:
        group = groups.setdefault(uf.find(ids[0]), _Group())
        group.records.append(paper)
        for i in ids:
            if i not in group.ids:
                group.ids.append(i)

    papers: list[PaperRef] = []
    canonical_of: dict[str, str] = {}
    for group in groups.values():
        merged = _merge(group)
        papers.append(merged)
        for i in group.ids:
            canonical_of[i] = merged.paper_id

    passages: list[Passage] = []
    seen: set[str] = set()
    for f in findings:
        for p in f.passages:
            if p.passage_id in seen:
                continue
            seen.add(p.passage_id)
            pid = normalize_paper_id(p.paper_id)
            target = canonical_of.get(pid)
            if target is None:
                logger.warning("passage %s refers to unknown paper %s", p.passage_id, pid)
                target = pid
            passages.append(
                p if target == p.paper_id else p.model_copy(update={"paper_id": target})
            )
    return papers, passages


__all__ = ["dedupe"]
