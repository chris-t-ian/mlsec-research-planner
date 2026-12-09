"""Paper-id normalisation shared by dedupe and the source clients.

Normal form (see contracts.PAPER_ID_RE): arXiv ids without version suffix, DOIs lowercased.
"""

from __future__ import annotations

import re

_ARXIV_NEW = re.compile(r"^(\d{4}\.\d{4,5})(v\d+)?$")
_ARXIV_OLD = re.compile(r"^([a-z\-]+(\.[A-Z]{2})?/\d{7})(v\d+)?$")
_ARXIV_PREFIXES = ("arxiv:", "arXiv:", "ARXIV:")
_ARXIV_URL = re.compile(r"^https?://(export\.)?arxiv\.org/(abs|pdf)/", re.IGNORECASE)
_DOI_PREFIX = re.compile(r"^(doi:|https?://(dx\.)?doi\.org/)", re.IGNORECASE)
_DOI = re.compile(r"^10\.\d{4,9}/\S+$")
_LOCAL_SLUG = re.compile(r"[^a-z0-9_\-]+")

# Canonical-id preference when one paper carries several ids (lower wins).
_PREFIX_RANK = {"arxiv": 0, "doi": 1, "s2": 2, "openalex": 3, "local": 4}


def arxiv_paper_id(raw: str) -> str | None:
    """``2112.03570v2`` / ``arXiv:2112.03570`` / abs or pdf URL -> ``arxiv:2112.03570``.

    None if ``raw`` is not an arXiv id.
    """
    s = _ARXIV_URL.sub("", raw.strip())
    s = s.removesuffix(".pdf")
    for prefix in _ARXIV_PREFIXES:
        s = s.removeprefix(prefix)
    if m := _ARXIV_NEW.match(s):
        return f"arxiv:{m.group(1)}"
    if m := _ARXIV_OLD.match(s):
        return f"arxiv:{m.group(1)}"
    return None


def doi_paper_id(raw: str) -> str | None:
    """``10.1145/ABC`` / ``https://doi.org/10.1145/ABC`` -> ``doi:10.1145/abc``; None if no DOI."""
    s = _DOI_PREFIX.sub("", raw.strip()).lower()
    return f"doi:{s}" if _DOI.match(s) else None


def local_paper_id(raw: str) -> str | None:
    """``Xue 2026`` -> ``local:xue_2026`` (pattern ``[a-z0-9_-]+``); None if nothing is left."""
    slug = _LOCAL_SLUG.sub("_", raw.strip().lower()).strip("_")
    return f"local:{slug}" if slug else None


def normalize_paper_id(paper_id: str) -> str:
    """Normal form of a contract PaperId: arXiv without version, DOI lowercased.

    Other schemes (s2, openalex, local) are returned unchanged.
    """
    scheme, _, _ = paper_id.partition(":")
    if scheme == "arxiv":
        return arxiv_paper_id(paper_id) or paper_id
    if scheme == "doi":
        return doi_paper_id(paper_id) or paper_id.lower()
    return paper_id


def id_rank(paper_id: str) -> int:
    """Preference of ``paper_id`` as canonical id: arxiv < doi < s2 < openalex < local."""
    return _PREFIX_RANK.get(paper_id.partition(":")[0], len(_PREFIX_RANK))


__all__ = [
    "arxiv_paper_id",
    "doi_paper_id",
    "id_rank",
    "local_paper_id",
    "normalize_paper_id",
]
