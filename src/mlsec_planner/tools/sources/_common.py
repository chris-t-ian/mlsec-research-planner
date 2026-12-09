"""Shared pieces of the HTTP source clients: request -> HttpFetcher -> parse -> SearchResponse.

Retrieved titles and abstracts are untrusted: `sanitize_source_text` is applied once, here,
when the PaperRef / Passage is built, so the stored, prompted and quote-checked text are
identical.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import ClassVar

from mlsec_planner.config import Settings
from mlsec_planner.contracts import PaperRef, Passage, SearchRequest, SearchResponse, Source
from mlsec_planner.generation.prompts import sanitize_source_text
from mlsec_planner.tools.sources._http import ErrorKind, Fetched, HttpFetcher
from mlsec_planner.tools.sources.ids import id_rank

logger = logging.getLogger(__name__)

MAX_PASSAGE_CHARS = 4000  # contracts.Passage.text max_length


class ParseError(ValueError):
    """The response body does not have the documented shape."""


def clean(text: str | None) -> str:
    """Sanitised, whitespace-collapsed untrusted text ("" for None)."""
    if not text:
        return ""
    return " ".join(sanitize_source_text(text).split())


def valid_year(year: object) -> int | None:
    return year if isinstance(year, int) and 1990 <= year <= 2100 else None


@dataclass(frozen=True)
class Record:
    """One paper as a source returned it, before contract objects are built."""

    ids: list[str]  # normalised PaperIds, any order; empty -> dropped
    title: str
    abstract: str | None = None
    authors: tuple[str, ...] = ()
    year: int | None = None
    venue: str | None = None
    url: str | None = None


def build(records: list[Record], source: Source) -> tuple[list[PaperRef], list[Passage]]:
    """PaperRefs (canonical id = best scheme) and one '#abstract' passage per record with an
    abstract. Records without a usable id or title are dropped and logged."""
    papers: list[PaperRef] = []
    passages: list[Passage] = []
    seen: set[str] = set()
    for rec in records:
        ids = list(dict.fromkeys(rec.ids))
        title = clean(rec.title)
        if not ids or not title:
            logger.info("%s: record without id or title dropped", source.value)
            continue
        canonical = min(ids, key=lambda i: (id_rank(i), ids.index(i)))
        if canonical in seen:
            continue
        seen.add(canonical)
        papers.append(
            PaperRef(
                paper_id=canonical,
                alt_ids=[i for i in ids if i != canonical],
                title=title,
                authors=[a for a in (clean(x) for x in rec.authors) if a],
                year=valid_year(rec.year),
                venue=clean(rec.venue) or None,
                url=rec.url or None,
                found_via=[source],
            )
        )
        abstract = clean(rec.abstract)
        if not abstract:
            continue
        text = f"{title}\n\n{abstract}"
        if len(text) > MAX_PASSAGE_CHARS:
            logger.info(
                "%s: abstract of %s cut to %d chars", source.value, canonical, MAX_PASSAGE_CHARS
            )
            text = text[:MAX_PASSAGE_CHARS].rstrip()
        passages.append(
            Passage(
                passage_id=f"{canonical}#abstract",
                paper_id=canonical,
                kind="abstract",
                text=text,
                source=source,
            )
        )
    return papers, passages


@dataclass
class HttpSourceDeps:
    """What an HTTP source client needs. `fetcher` wraps the shared per-source RateLimiter,
    the ResponseCache and demo mode (built by tools.sources.factory). `api_key`:
    SEMANTIC_SCHOLAR_API_KEY (optional) or OPENALEX_API_KEY (required by OpenAlex).
    """

    settings: Settings
    fetcher: HttpFetcher
    api_key: str | None = None


@dataclass(frozen=True)
class HttpRequest:
    url: str
    params: Mapping[str, str | int]
    headers: Mapping[str, str]


class PrecheckError(Exception):
    """Raised by `request` when a precondition `precheck` should have caught does not hold;
    `search` turns it into the same ToolError as a failed precheck."""

    def __init__(self, kind: ErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


class HttpSourceClient(ABC):
    """Base of the HTTP sources. Subclasses build the request and parse the body.

    `search` never raises: fetch errors, parse errors and bugs all come back as
    SearchResponse.error.
    """

    name: ClassVar[Source]

    def __init__(self, deps: HttpSourceDeps) -> None:
        self.deps = deps
        self.fetcher = deps.fetcher

    def precheck(self, req: SearchRequest) -> tuple[ErrorKind, str] | None:
        """An error to return without any request (e.g. a missing API key), or None."""
        return None

    @abstractmethod
    def request(self, req: SearchRequest) -> HttpRequest: ...

    @abstractmethod
    def parse(self, body: str, req: SearchRequest) -> list[Record]:
        """Records in the source's ranking order. Raise ParseError on an unexpected shape."""

    def on_response(self, fetched: Fetched) -> None:
        """Hook for live responses (e.g. logging budget headers). Default: nothing."""
        return None

    def _fail(
        self, req: SearchRequest, kind: ErrorKind, msg: str, retryable: bool
    ) -> SearchResponse:
        err = self.fetcher.error(kind, msg, retryable=retryable, query=req.query)
        return SearchResponse(source=self.name, request=req, error=err)

    def search(self, req: SearchRequest) -> SearchResponse:
        return self._run(req, self.request)

    def _run(
        self, req: SearchRequest, build_request: Callable[[SearchRequest], HttpRequest]
    ) -> SearchResponse:
        try:
            pre = self.precheck(req)
            if pre is not None:
                return self._fail(req, pre[0], pre[1], retryable=False)
            r = build_request(req)
            fetched = self.fetcher.get(
                r.url,
                r.params,
                query=req.query,
                headers=r.headers,
                validate=lambda body: self.parse(body, req),  # only parseable bodies are cached
            )
            if not isinstance(fetched, Fetched):
                return SearchResponse(source=self.name, request=req, error=fetched)
            if not fetched.from_cache:
                self.on_response(fetched)
            records = self.parse(fetched.body, req)
            papers, passages = build(records[: req.max_results], self.name)
            return SearchResponse(
                source=self.name,
                request=req,
                papers=papers,
                passages=passages,
                from_cache=fetched.from_cache,
            )
        except PrecheckError as exc:
            return self._fail(req, exc.kind, exc.message, retryable=False)
        except ParseError as exc:
            logger.warning("%s: unexpected response: %s", self.name.value, exc)
            return self._fail(
                req, "parse", f"{self.name.value} returned an unexpected response", False
            )
        except Exception:
            logger.exception("%s: search failed", self.name.value)
            return self._fail(req, "http", f"{self.name.value} search failed", False)


__all__ = [
    "HttpRequest",
    "HttpSourceClient",
    "HttpSourceDeps",
    "ParseError",
    "PrecheckError",
    "Record",
    "build",
    "clean",
]
