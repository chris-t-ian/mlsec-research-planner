"""Builds the literature sources once per process (or per graph run) and shares them.

One RateLimiter per HTTP source, one ResponseCache and one httpx.Client, created here and
injected into every client; literature workers (concurrent `Send` branches) all get the same
instances, so limits hold across workers. No module-level globals.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

import httpx

from mlsec_planner.config import ConfigError, HttpSourceConfig, Settings
from mlsec_planner.contracts import Source
from mlsec_planner.retrieval.strategies import RetrievalDeps
from mlsec_planner.tools.sources._http import HttpFetcher, HttpRuntime
from mlsec_planner.tools.sources.base import SourceClient
from mlsec_planner.tools.sources.cache import ResponseCache
from mlsec_planner.tools.sources.clients import (
    ArxivClient,
    HttpSourceDeps,
    LocalKBClient,
    LocalKBDeps,
    OpenAlexClient,
    SemanticScholarClient,
)
from mlsec_planner.tools.sources.rate_limit import RateLimiter

HTTP_SOURCES = (Source.ARXIV, Source.SEMANTIC_SCHOLAR, Source.OPENALEX)


class SourceDisabledError(ConfigError):
    """A source that is switched off (``sources.<name>.enabled: false``) was requested."""

    def __init__(self, source: Source) -> None:
        self.source = source
        super().__init__(
            f"Source '{source.value}' is disabled in config/settings.yaml "
            f"(sources.{source.value}.enabled: false). Enable it there or leave it out."
        )


def is_enabled(settings: Settings, source: Source) -> bool:
    if source is Source.LOCAL_KB:
        return settings.sources.local_kb.enabled
    return source_config(settings, source).enabled


def enabled_sources(settings: Settings) -> list[Source]:
    """Every enabled source, in ``Source`` order."""
    return [s for s in Source if is_enabled(settings, s)]


def source_config(settings: Settings, source: Source) -> HttpSourceConfig:
    cfg = settings.sources
    return {
        Source.ARXIV: cfg.arxiv,
        Source.SEMANTIC_SCHOLAR: cfg.semantic_scholar,
        Source.OPENALEX: cfg.openalex,
    }[source]


@dataclass
class SourceInfra:
    """Shared, process-wide pieces of the HTTP sources."""

    settings: Settings
    http: httpx.Client
    cache: ResponseCache
    limiters: dict[Source, RateLimiter]
    runtime: HttpRuntime = field(default_factory=HttpRuntime)

    def fetcher(self, source: Source) -> HttpFetcher:
        s = self.settings.sources
        return HttpFetcher(
            source,
            source_config(self.settings, source),
            self.http,
            self.limiters[source],
            self.cache,
            demo_mode=s.demo_mode,
            cache_ttl_s=s.cache_ttl_h * 3600,
            runtime=self.runtime,
        )

    def close(self) -> None:
        self.http.close()


def build_infra(
    settings: Settings,
    *,
    transport: httpx.BaseTransport | None = None,
    runtime: HttpRuntime | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> SourceInfra:
    """Create the shared limiters, cache and HTTP client. Tests pass an
    ``httpx.MockTransport`` and a fake runtime/clock."""
    rt = runtime or HttpRuntime()
    limiters = {
        src: RateLimiter(
            source_config(settings, src).min_interval_s,
            source_config(settings, src).max_concurrent,
            clock=clock,
            sleep=rt.sleep,
        )
        for src in HTTP_SOURCES
        if is_enabled(settings, src)
    }
    cache = ResponseCache(
        settings.paths.resolve().cache_dir / settings.sources.cache_file, now=rt.now
    )
    http = httpx.Client(
        transport=transport,
        headers={"User-Agent": settings.sources.user_agent},
        follow_redirects=True,
    )
    return SourceInfra(settings=settings, http=http, cache=cache, limiters=limiters, runtime=rt)


def _secret(settings: Settings, name: str) -> str | None:
    value = getattr(settings, name, None)
    if value is None:
        return None
    return value.get_secret_value() or None


def http_deps(infra: SourceInfra, source: Source) -> HttpSourceDeps:
    if source not in infra.limiters:
        raise SourceDisabledError(source)
    api_key = {
        Source.SEMANTIC_SCHOLAR: _secret(infra.settings, "semantic_scholar_api_key"),
        Source.OPENALEX: _secret(infra.settings, "openalex_api_key"),
    }.get(source)
    return HttpSourceDeps(settings=infra.settings, fetcher=infra.fetcher(source), api_key=api_key)


def build_source_clients(
    infra: SourceInfra,
    retrieval: RetrievalDeps | None,
    sources: Iterable[Source] | None = None,
) -> dict[Source, SourceClient]:
    """One client per enabled source, all sharing ``infra``; disabled sources are not built.
    ``sources`` None: every enabled source. Naming a disabled source raises
    ``SourceDisabledError``. ``retrieval`` None leaves the local KB answering with a
    ToolError (e.g. no index in a test)."""
    settings = infra.settings
    if sources is not None:
        wanted = set(sources)
        for s in Source:
            if s in wanted and not is_enabled(settings, s):
                raise SourceDisabledError(s)
    else:
        wanted = set(enabled_sources(settings))
    builders: dict[Source, Callable[[], SourceClient]] = {
        Source.LOCAL_KB: lambda: LocalKBClient(LocalKBDeps(settings=settings, retrieval=retrieval)),
        Source.ARXIV: lambda: ArxivClient(http_deps(infra, Source.ARXIV)),
        Source.SEMANTIC_SCHOLAR: lambda: SemanticScholarClient(
            http_deps(infra, Source.SEMANTIC_SCHOLAR)
        ),
        Source.OPENALEX: lambda: OpenAlexClient(http_deps(infra, Source.OPENALEX)),
    }
    return {s: build() for s, build in builders.items() if s in wanted}


__all__ = [
    "HTTP_SOURCES",
    "SourceDisabledError",
    "SourceInfra",
    "build_infra",
    "build_source_clients",
    "enabled_sources",
    "http_deps",
    "is_enabled",
    "source_config",
]
