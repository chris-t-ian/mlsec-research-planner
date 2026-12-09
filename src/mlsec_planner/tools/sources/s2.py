"""Semantic Scholar paper relevance search as a literature source.

GET {base_url}/paper/search?query=...&limit=...&fields=...[&year=YYYY-]
Response: {"total": n, "offset": 0, "data": [{"paperId", "externalIds": {"ArXiv", "DOI"},
"title", "abstract", "authors": [{"name"}], "year", "venue", "url"}, ...]}.
Shapes as used by the existing citation-graph wrapper; the API docs page renders
client-side and could not be checked (docs/decisions/stream-B.md). Recorded fixtures
(scripts/record_source_fixtures.py) confirm them.

No API key by default: the unauthenticated shared pool (about 1 request/s, at most 3
concurrent, enforced by the shared limiter). If SEMANTIC_SCHOLAR_API_KEY is set it is sent
as the `x-api-key` header (never cached, never logged).
"""

from __future__ import annotations

import json
import re
from typing import Any, ClassVar

from mlsec_planner.contracts import SearchRequest, Source
from mlsec_planner.tools.sources._common import HttpRequest, HttpSourceClient, ParseError, Record
from mlsec_planner.tools.sources.ids import arxiv_paper_id, doi_paper_id

FIELDS = "paperId,externalIds,title,abstract,authors,year,venue,url"
_S2_ID = re.compile(r"^[0-9a-f]{40}$")


def _ids(item: dict[str, Any]) -> list[str]:
    ext = item.get("externalIds") or {}
    if not isinstance(ext, dict):
        ext = {}
    ids: list[str] = []
    if isinstance(arxiv := ext.get("ArXiv"), str) and (pid := arxiv_paper_id(arxiv)):
        ids.append(pid)
    if isinstance(doi := ext.get("DOI"), str) and (pid := doi_paper_id(doi)):
        ids.append(pid)
    if isinstance(s2 := item.get("paperId"), str) and _S2_ID.match(s2):
        ids.append(f"s2:{s2}")
    return ids


def parse_search(body: str) -> list[Record]:
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ParseError("body is not JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("data", []), list):
        raise ParseError("expected an object with a 'data' list")
    records: list[Record] = []
    for item in data.get("data") or []:
        if not isinstance(item, dict):
            continue
        authors = item.get("authors") or []
        records.append(
            Record(
                ids=_ids(item),
                title=item.get("title") or "",
                abstract=item.get("abstract"),
                authors=tuple(
                    a["name"]
                    for a in authors
                    if isinstance(a, dict) and isinstance(a.get("name"), str)
                ),
                year=item.get("year"),
                venue=item.get("venue") if isinstance(item.get("venue"), str) else None,
                url=item.get("url") if isinstance(item.get("url"), str) else None,
            )
        )
    return records


class SemanticScholarClient(HttpSourceClient):
    """Semantic Scholar search on the unauthenticated shared pool (about 1 request/s, at most
    3 concurrent, backoff on 429). Sends deps.api_key as x-api-key if
    SEMANTIC_SCHOLAR_API_KEY is set. Passages: title + abstract; no abstract -> PaperRef only.
    """

    name: ClassVar[Source] = Source.SEMANTIC_SCHOLAR

    def request(self, req: SearchRequest) -> HttpRequest:
        params: dict[str, str | int] = {
            "query": req.query,
            "limit": req.max_results,
            "fields": FIELDS,
        }
        if req.year_from is not None:
            params["year"] = f"{req.year_from}-"
        headers = {"x-api-key": self.deps.api_key} if self.deps.api_key else {}
        base = self.deps.settings.sources.semantic_scholar.base_url.rstrip("/")
        return HttpRequest(url=f"{base}/paper/search", params=params, headers=headers)

    def parse(self, body: str, req: SearchRequest) -> list[Record]:
        return parse_search(body)


__all__ = ["FIELDS", "SemanticScholarClient", "parse_search"]
