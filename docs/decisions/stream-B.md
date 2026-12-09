# Stream B decision log

One entry per ambiguity resolved without asking (format: date | question | options | choice | reason).

- 2026-12-09 | Local KB failures have no fitting ToolError kind | new kind / map | invalid query -> parse, index missing/broken -> not_found, other -> http; all non-retryable | Chris confirmed (stop 1); no contract change
- 2026-12-09 | Run the local KB integration test myself? | run / hand over | hand over the command | real index + torch + embedding model is near the 2 GB limit, and opening the shared Chroma dir may write to it
- 2026-12-09 | Where do new HTTP settings live, given the legacy `arxiv:`/`semantic_scholar:` sections? | reuse legacy sections / new keys under `sources:` | `sources.{arxiv,semantic_scholar,openalex}` | prompt restricts Stream B to `sources:`; legacy path must not be extended
- 2026-12-09 | Encode CLAUDE.md rate rules as config bounds? | free values / validated bounds | arXiv min_interval >= 3 s and max_concurrent == 1; S2 >= 1 s and <= 3 concurrent | CLAUDE.md says these are rules, not tunables (same pattern as legacy ArxivConfig ge=3)
- 2026-12-09 | OpenAlex limits (not stated anywhere) | copy S2 / looser | 0.2 s interval (validated >= 0.1), 3 concurrent | conservative; revisit when the access terms are verified in Task 6
- 2026-12-09 | Cache TTL in live mode | none / fixed / setting | `sources.cache_ttl_h`, default 168 h; demo mode ignores age | saves rate-limit budget during development; literature changes slowly
- 2026-12-09 | Cache file | one per source / one shared | one SQLite file `paths.cache_dir/sources.sqlite3`, source in the primary key | simpler, one place to ship for demo mode
- 2026-12-09 | Cache skeleton API (get(source, SearchRequest) -> SearchResponse) | keep / replace | replaced by raw-body get/put keyed by sha256(source + normalised request); xfail tests replaced by real ones | Chris decision 5 (stop 1)
- 2026-12-09 | Secrets in requests | allow in URL / params+headers only | secrets only in params (stripped from key and stored request) or headers (never stored); a URL with a query string is refused (ValueError, programming error) | guarantees keys cannot reach the cache file
- 2026-12-09 | Which ToolError for exhausted retries / fatal statuses | - | 429 -> rate_limited (retryable), 5xx/connection -> http (retryable), timeout -> timeout (retryable), 404 -> not_found, other 4xx -> http (not retryable), Retry-After above max_retry_after_s -> rate_limited (retryable, no wait) | maps HTTP semantics onto the frozen kinds; messages carry no URL or key
- 2026-12-09 | Retry-After handling | per-request only / shared | the waiting request sleeps Retry-After and the shared limiter is deferred, so all workers of that source pause | a 429 on a shared pool applies to every worker
- 2026-12-09 | HttpSourceDeps shape | keep (http, limiter, cache, demo_mode) / wrap in fetcher | `HttpSourceDeps(settings, fetcher, api_key)`; fetcher built by tools.sources.factory | one place enforces limiter+cache+demo mode; clients cannot bypass it
- 2026-12-09 | User-Agent | with contact e-mail / generic | generic `mlsec-research-planner/0.1` | CLAUDE.md privacy rule; OpenAlex polite pool is retired anyway
