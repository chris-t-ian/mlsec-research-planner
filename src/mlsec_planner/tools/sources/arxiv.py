"""arXiv export API search as a literature source.

Rate rule (arXiv API Terms of Use, https://info.arxiv.org/help/api/tou.html, section
"Limitations > Rate limits", checked 2026-12-09): "When using the legacy APIs (including
OAI-PMH, RSS, and the arXiv API), make no more than one request every three seconds, and
limit requests to a single connection at a time." The User's Manual (section 3.1.1.2)
repeats it as "incorporate a 3 second delay". Enforced by the shared arXiv RateLimiter
(sources.arxiv: min_interval_s >= 3, max_concurrent == 1, both validated in config.py).

Request (User's Manual 3.1.1, 5.1): search_query with field prefix `all:`, start,
max_results, sortBy=relevance, sortOrder=descending; year_from as the documented
`submittedDate:[YYYYMMDDTTTT TO YYYYMMDDTTTT]` range.
Response: Atom feed; <id> is http://arxiv.org/abs/<id>[vN] (version stripped here),
<arxiv:doi xmlns:arxiv="http://arxiv.org/schemas/atom"> holds a bare DOI.
"""

from __future__ import annotations

import logging
import re
from typing import ClassVar
from xml.etree import ElementTree as ET

from mlsec_planner.contracts import SearchRequest, SearchResponse, Source
from mlsec_planner.tools.sources._common import HttpRequest, HttpSourceClient, ParseError, Record
from mlsec_planner.tools.sources._http import ErrorKind
from mlsec_planner.tools.sources.ids import arxiv_paper_id, doi_paper_id

ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV = "{http://arxiv.org/schemas/atom}"
MAX_TERMS = 8
# Words with a meaning in arXiv query syntax, and very common words that only narrow an
# AND query without adding precision.
_DROP = frozenset(
    {"and", "or", "andnot", "not", "to", "the", "a", "an", "of", "for", "in", "on", "with", "by"}
)
# Generic words dropped only from the relaxed OR query: in an OR they match nearly every
# security paper and swamp the informative terms. The strict AND query keeps them.
_RELAXED_DROP = frozenset(
    {
        "via",
        "against",
        "using",
        "use",
        "based",
        "model",
        "models",
        "data",
        "attack",
        "attacks",
        "method",
        "approach",
        "study",
    }
)
_TERM = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-]*")
logger = logging.getLogger(__name__)
logger.debug("arXiv relaxed OR query drops generic words: %s", sorted(_RELAXED_DROP))


def query_terms(query: str, relaxed: bool = False) -> list[str]:
    """Distinct lower-case search words of `query` (syntax words dropped), at most MAX_TERMS.
    `relaxed=True` also drops the generic words of _RELAXED_DROP (OR query only)."""
    drop = _DROP | _RELAXED_DROP if relaxed else _DROP
    terms = [t for t in _TERM.findall(query) if t.lower() not in drop]
    return list(dict.fromkeys(t.lower() for t in terms))[:MAX_TERMS]


def build_search_query(query: str, year_from: int | None, relaxed: bool = False) -> str:
    """`all:t1 AND all:t2 ...` from the words of `query` (no quotes, brackets, field prefixes
    or boolean operators survive), plus a submittedDate range for `year_from`.
    `relaxed=True` joins the terms with OR instead (the zero-result retry, see ArxivClient)."""
    terms = query_terms(query, relaxed)
    if not terms:
        raise ValueError("query has no searchable words")
    q = (" OR " if relaxed else " AND ").join(f"all:{t}" for t in terms)
    if year_from is not None:
        q = f"({q}) AND submittedDate:[{year_from}01010000 TO 209912312359]"
    return q


def _text(el: ET.Element | None) -> str | None:
    if el is None or el.text is None:
        return None
    return " ".join(el.text.split()) or None


def parse_feed(body: str) -> list[Record]:
    if "<!DOCTYPE" in body or "<!ENTITY" in body:  # never expand entities from the network
        raise ParseError("DTD in response")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise ParseError("body is not XML") from exc
    if root.tag != f"{ATOM}feed":
        raise ParseError("expected an Atom feed")
    records: list[Record] = []
    for entry in root.findall(f"{ATOM}entry"):
        raw_id = _text(entry.find(f"{ATOM}id")) or ""
        if "/api/errors" in raw_id:
            raise ParseError(f"arXiv API error: {_text(entry.find(f'{ATOM}summary'))}")
        pid = arxiv_paper_id(raw_id)
        ids = [pid] if pid else []
        doi = _text(entry.find(f"{ARXIV}doi"))
        if pid and doi and (d := doi_paper_id(doi)):
            ids.append(d)
        published = _text(entry.find(f"{ATOM}published")) or ""
        year = int(published[:4]) if published[:4].isdigit() else None
        authors = tuple(
            name for a in entry.findall(f"{ATOM}author") if (name := _text(a.find(f"{ATOM}name")))
        )
        records.append(
            Record(
                ids=ids,
                title=_text(entry.find(f"{ATOM}title")) or "",
                abstract=_text(entry.find(f"{ATOM}summary")),
                authors=authors,
                year=year,
                venue=_text(entry.find(f"{ARXIV}journal_ref")),
                url=f"https://arxiv.org/abs/{pid.removeprefix('arxiv:')}" if pid else None,
            )
        )
    return records


class ArxivClient(HttpSourceClient):
    """arXiv API search, at most one request every 3 seconds on a single connection.
    Returns title + abstract as passages; ids without version suffix."""

    name: ClassVar[Source] = Source.ARXIV

    def precheck(self, req: SearchRequest) -> tuple[ErrorKind, str] | None:
        try:
            build_search_query(req.query, req.year_from)
        except ValueError as exc:
            return "parse", str(exc)
        return None

    def search(self, req: SearchRequest) -> SearchResponse:
        """Strict AND query first; if it finds nothing, exactly one relaxed (OR) query, still
        sorted by relevance, so papers matching most terms rank first. Deterministic; each
        request passes the shared 3 s limiter. Errors and single-term queries are not retried."""
        resp = self._run(req, self.request)
        if (
            resp.error is None
            and not resp.papers
            and len(query_terms(req.query)) > 1
            and query_terms(req.query, relaxed=True)
        ):
            relaxed = self._run(req, self.relaxed_request)
            if relaxed.error is None:
                return relaxed
            # the strict query succeeded with 0 papers: that stays the answer
            logger.warning(
                "arXiv relaxed query failed (%s), returning the strict empty result",
                relaxed.error.kind,
            )
        return resp

    def request(self, req: SearchRequest) -> HttpRequest:
        return self._request(req, relaxed=False)

    def relaxed_request(self, req: SearchRequest) -> HttpRequest:
        return self._request(req, relaxed=True)

    def _request(self, req: SearchRequest, *, relaxed: bool) -> HttpRequest:
        params: dict[str, str | int] = {
            "search_query": build_search_query(req.query, req.year_from, relaxed),
            "start": 0,
            "max_results": req.max_results,
            "sortBy": "relevance",
            "sortOrder": "descending",
        }
        return HttpRequest(url=self.deps.settings.sources.arxiv.base_url, params=params, headers={})

    def parse(self, body: str, req: SearchRequest) -> list[Record]:
        return parse_feed(body)


__all__ = ["ArxivClient", "build_search_query", "parse_feed"]
