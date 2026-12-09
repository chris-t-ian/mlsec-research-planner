# Spec 2026-12-09 stream-b: patient S2 retries + arXiv zero-result queries

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-B, branch stream-b, at main e99d1ee.
Evidence: docs/proposals/2026-12-09-e2e-dev01-dev03.md (findings 4 and 5).

## 1. Semantic Scholar 429s (Chris decision: more patient retries, within approved bounds)
In both e2e runs, 4 of ~6 S2 queries failed with HTTP 429 after retries (unauthenticated pool,
3 workers in parallel). Task:
- Verify with tests that on 429 the fetcher honours Retry-After (capped by max_retry_after_s),
  uses full-jitter backoff, and that retries of one request also go through the shared limiter
  (a retry must not bypass min_interval_s / max_concurrent).
- Raise S2 patience in config/settings.yaml `sources.semantic_scholar` only (you own `sources:`
  keys; Chris approved the change today): e.g. max_retries 6 (bound 8), backoff_base_s 2,
  backoff_max_s 30. Choose values so a worst-case S2 call stays under ~2 min; state the worst-case
  time in the decision log. Do not change bounds in config.py.
- If you find that 429s are mostly caused by our own burst (3 workers starting together),
  fix that in the limiter instead and say so.

## 2. arXiv zero results
12 of 22 arXiv queries returned 0 papers. `arxiv.py:39 build_search_query` ANDs every word as
`all:t1 AND all:t2 ...`, so 4 to 6 word queries rarely match. Task: make queries recall-oriented
without flooding: e.g. AND of the query's terms first and, only if that returns 0 entries, one
relaxed retry (OR of terms, or AND of the most specific subset) sorted by relevance. Each extra
request counts against the 1 req / 3 s limiter. Decide the strategy, log it (D-number) with the
reasoning, and keep it deterministic. Unit tests with MockTransport: zero-result AND query
triggers exactly one relaxed request; non-empty AND query triggers none; demo mode serves both
from cache; cache keys differ for the two queries.
No live calls. If you think the relaxed query needs a live check, list 3 example queries for the
orchestrator to try later.

## Acceptance
- `uv run just test` green; no test weakened; ruff clean. One commit per part.

## Do not touch
contracts.py, config.py (bounds), agent/, experiments/, settings.yaml outside `sources:`,
prompts, benchmarks/, CLAUDE.md, docs/handoff.md, pyproject.toml/uv.lock. Never run the fixture
recorder or any network call.

## Planned stop
After both commits: final report (max 15 lines).
