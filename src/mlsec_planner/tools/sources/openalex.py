"""OpenAlex works search as a literature source.

GET {base_url}/works?search=...&per_page=...&api_key=...[&filter=from_publication_date:YYYY-01-01]
Response: {"meta": {...}, "results": [work, ...]}. Work fields used: id
("https://openalex.org/W..."), doi ("https://doi.org/..."), ids, title / display_name,
publication_year, authorships[].author.display_name, abstract_inverted_index
(word -> positions; OpenAlex ships no plaintext abstracts), primary_location, locations.

Access (Chris, verified 2026-12-10): OPENALEX_API_KEY is optional. If set it is sent as the
`api_key` query parameter (stripped from the cache key, never stored or logged); if not, requests
go without it and one warning is logged at client construction. Budgets: with key $1/day (10k
credits), without $0.10/day (1k); search 10 credits, singleton 0, list 1; 30 req/s; resets
00:00 UTC. Budget headers (BUDGET_HEADERS) are logged per live response; a 429 also logs the
two *-Required headers. Header values only, never the URL.

arXiv mapping: arXiv's DataCite DOI (10.48550/arxiv.<id>), `ids.arxiv` if present, and
arxiv.org abs/pdf URLs in the locations. Exact shapes are confirmed by recorded fixtures.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from typing import Any, ClassVar

from mlsec_planner.contracts import SearchRequest, Source
from mlsec_planner.tools.sources._common import (
    HttpRequest,
    HttpSourceClient,
    HttpSourceDeps,
    ParseError,
    Record,
)
from mlsec_planner.tools.sources._http import Fetched
from mlsec_planner.tools.sources.ids import arxiv_paper_id, doi_paper_id

logger = logging.getLogger(__name__)

# Confirmed present on real responses, 2026-12-10 (Chris).
BUDGET_HEADERS = (
    "X-RateLimit-Cost-USD",
    "X-RateLimit-Remaining-USD",
    "X-RateLimit-Limit-USD",
    "X-RateLimit-Credits-Used",
    "X-RateLimit-Remaining",
    "X-RateLimit-Reset",
)
# Additionally logged on a 429.
RATE_LIMITED_HEADERS = ("X-RateLimit-Credits-Required", "X-RateLimit-Cost-Required-USD")
_OPENALEX_ID = re.compile(r"(?:^|/)(W\d+)$")
_ARXIV_DOI = re.compile(r"^10\.48550/arxiv\.(.+)$", re.IGNORECASE)
_ARXIV_URL = re.compile(r"arxiv\.org/(?:abs|pdf)/([^?#\s]+?)(?:\.pdf)?$", re.IGNORECASE)


def reconstruct_abstract(index: Any) -> str | None:
    """Abstract text from an abstract_inverted_index ({word: [positions]}); None if absent or
    malformed."""
    if not isinstance(index, dict) or not index:
        return None
    slots: dict[int, str] = {}
    for word, positions in index.items():
        if not isinstance(word, str) or not isinstance(positions, list):
            return None
        for pos in positions:
            if isinstance(pos, int) and pos >= 0:
                slots[pos] = word
    if not slots:
        return None
    return " ".join(slots[i] for i in sorted(slots))


def _arxiv_id(work: dict[str, Any], doi: str | None) -> str | None:
    """First arXiv id found: arXiv DataCite DOI, ids.arxiv, then arxiv.org location URLs."""
    candidates: list[str] = []
    if doi and (m := _ARXIV_DOI.match(doi.removeprefix("doi:"))):
        candidates.append(m.group(1))
    ids = work.get("ids") if isinstance(work.get("ids"), dict) else {}
    if isinstance(raw := ids.get("arxiv"), str):
        candidates += [raw, raw.rsplit("/", 1)[-1]]
    locations = work.get("locations") if isinstance(work.get("locations"), list) else []
    for loc in [work.get("primary_location"), *locations]:
        if not isinstance(loc, dict):
            continue
        for key in ("landing_page_url", "pdf_url"):
            url = loc.get(key)
            if isinstance(url, str) and (m := _ARXIV_URL.search(url)):
                candidates.append(m.group(1))
    return next((pid for c in candidates if (pid := arxiv_paper_id(c))), None)


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def parse_works(body: str) -> list[Record]:
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ParseError("body is not JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ParseError("expected an object with a 'results' list")
    records: list[Record] = []
    for work in data["results"]:
        if not isinstance(work, dict):
            continue
        raw_doi = _str(work.get("doi")) or _str((work.get("ids") or {}).get("doi"))
        doi = doi_paper_id(raw_doi) if raw_doi else None
        ids = [i for i in (_arxiv_id(work, doi), doi) if i]
        if (oa := _str(work.get("id"))) and (m := _OPENALEX_ID.search(oa)):
            ids.append(f"openalex:{m.group(1)}")
        primary = (
            work.get("primary_location") if isinstance(work.get("primary_location"), dict) else {}
        )
        source = primary.get("source") if isinstance(primary.get("source"), dict) else {}
        authors = tuple(
            name
            for a in work.get("authorships") or []
            if isinstance(a, dict)
            and isinstance(a.get("author"), dict)
            and (name := _str(a["author"].get("display_name")))
        )
        records.append(
            Record(
                ids=ids,
                title=_str(work.get("title")) or _str(work.get("display_name")) or "",
                abstract=reconstruct_abstract(work.get("abstract_inverted_index")),
                authors=authors,
                year=work.get("publication_year"),
                venue=_str(source.get("display_name")),
                url=_str(primary.get("landing_page_url")) or raw_doi or oa,
            )
        )
    return records


def _present(headers: Mapping[str, str], names: tuple[str, ...]) -> dict[str, str]:
    lower = {k.lower(): v for k, v in headers.items()}
    return {h: lower[h.lower()] for h in names if h.lower() in lower}


class OpenAlexClient(HttpSourceClient):
    """OpenAlex works search. OPENALEX_API_KEY is optional (sent as api_key if set); without
    it one warning is logged at construction and requests go unauthenticated."""

    name: ClassVar[Source] = Source.OPENALEX

    def __init__(self, deps: HttpSourceDeps) -> None:
        super().__init__(deps)
        if not deps.api_key:
            logger.warning(
                "OPENALEX_API_KEY not set: OpenAlex requests are unauthenticated "
                "(budget $0.10/day instead of $1/day)"
            )

    def request(self, req: SearchRequest) -> HttpRequest:
        params: dict[str, str | int] = {"search": req.query, "per_page": req.max_results}
        if self.deps.api_key:
            params["api_key"] = self.deps.api_key
        if req.year_from is not None:
            params["filter"] = f"from_publication_date:{req.year_from}-01-01"
        base = self.deps.settings.sources.openalex.base_url.rstrip("/")
        return HttpRequest(url=f"{base}/works", params=params, headers={})

    def parse(self, body: str, req: SearchRequest) -> list[Record]:
        return parse_works(body)

    def on_response(self, fetched: Fetched) -> None:
        found = _present(fetched.headers, BUDGET_HEADERS)
        if found:
            logger.info("openalex budget: %s", ", ".join(f"{k}={v}" for k, v in found.items()))
        else:
            logger.info("openalex budget: no rate-limit headers in response")

    def on_rate_limited(self, headers: Mapping[str, str]) -> None:
        found = _present(headers, BUDGET_HEADERS + RATE_LIMITED_HEADERS)
        logger.warning(
            "openalex 429: %s",
            ", ".join(f"{k}={v}" for k, v in found.items()) or "no rate-limit headers",
        )


__all__ = [
    "BUDGET_HEADERS",
    "RATE_LIMITED_HEADERS",
    "OpenAlexClient",
    "parse_works",
    "reconstruct_abstract",
]
