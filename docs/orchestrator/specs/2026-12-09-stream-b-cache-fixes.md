# Spec 2026-12-09 stream-b: reviewer follow-ups (cache poisoning, assert)

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-B, branch stream-b, tip 397f0a3.
Do NOT merge or rebase main (the orchestrator does that).

## Goal (reviewer findings on 397f0a3)
1. `tools/sources/_http.py:212-216` caches every 2xx body before `_common.py:168` parses it. A 200
   with a malformed/HTML body then yields a "parse" ToolError for cache_ttl_h (168 h), and forever
   in demo mode. Fix: a response body only enters the cache after it parsed successfully (e.g.
   the fetcher takes a validate/parse callback, or the client commits the cache entry after
   parsing). A parse failure must not write a cache entry; an existing valid entry stays.
2. `tools/sources/openalex.py:139` `assert self.deps.api_key`: replace with an explicit check
   returning the same typed ToolError as `precheck` (asserts vanish under `python -O`).

## Acceptance
- New tests: 200 with an HTML/garbage body -> ToolError kind parse AND no cache row written; next
  call with a valid body succeeds and is cached; demo mode after a parse failure -> not_found
  (cache miss), not a stale parse error. Per source (arXiv XML, S2 JSON, OpenAlex JSON) at least
  one test, parametrised is fine.
- Test for the openalex missing-key path without relying on assert.
- `uv run just test`: same as before plus new tests (known judge budget failure and 3 fixture
  skips remain until merge with main); ruff clean; no test weakened.
- One commit per finding. Log decisions in docs/decisions/stream-B.md.

## Do not touch
contracts.py, agent/, experiments/, config.py (pending Chris's approval of the bounds; if the
fix needs a config change, stop), config/settings.yaml, prompts, benchmarks/, CLAUDE.md,
docs/handoff.md, pyproject.toml/uv.lock. Never run scripts/record_source_fixtures.py or any
network call.

## Planned stop
After both commits: final report (max 15 lines).
