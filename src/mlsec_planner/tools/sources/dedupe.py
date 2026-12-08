"""Merge literature findings across workers and rounds (skeleton)."""

from __future__ import annotations

from mlsec_planner.contracts import LiteratureFindings, PaperRef, Passage


def dedupe(findings: list[LiteratureFindings]) -> tuple[list[PaperRef], list[Passage]]:
    """Papers deduplicated on paper_id + alt_ids (a match on any id merges them: union of
    ids, found_via and in_local_kb). Passages deduplicated on passage_id and re-pointed to
    the surviving paper_id.
    """
    raise NotImplementedError
