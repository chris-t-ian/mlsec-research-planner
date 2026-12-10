# Spec 2026-12-10 stream-b: OpenAlex key optional + confirmed budget headers (Chris decision)

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-B, branch stream-b, at main 91a5ccd.

Chris decision (verified 2026-12-10 with one real request), verbatim:
1. Key optional: send api_key if OPENALEX_API_KEY is set, else call without it and log one
   warning at client construction. Missing key is no longer a ToolError. Measured budgets:
   with key $1/day (10k credits), without $0.10/day (1k credits); search = 10 credits,
   singleton = 0, list = 1; 30 req/s; daily reset 00:00 UTC.
2. BUDGET_HEADERS = X-RateLimit-Cost-USD, X-RateLimit-Remaining-USD, X-RateLimit-Limit-USD,
   X-RateLimit-Credits-Used, X-RateLimit-Remaining, X-RateLimit-Reset (all confirmed present).
   On 429 additionally log X-RateLimit-Credits-Required and X-RateLimit-Cost-Required-USD.
Update the settings.yaml comment and .env.example accordingly, log both as resolved in
docs/decisions/stream-B.md, tests offline with fake responses.

## Goal
- OpenAlex client: key optional as above; remove the MISSING_KEY precheck/PrecheckError path
  (stream-B.md lines 28, 44) if nothing else uses it; the key never appears in logs, errors,
  cache keys or recorded fixtures (test it). One warning per client construction, not per request.
- BUDGET_HEADERS exactly the six names above; on 429 also log the two *-Required headers.
  Header values only, never the request URL with the key.
- config/settings.yaml: only the comment on `openalex:` (line 176), e.g.
  "# API key optional (OPENALEX_API_KEY): with key $1/day (10k credits), without $0.10/day;
  search 10 credits; resets 00:00 UTC". Do not change values (min_interval_s etc. stay).
- .env.example: the OpenAlex comment says optional, with the two daily budgets.
- docs/decisions/stream-B.md: new rows marking open points (lines 28, 29) as RESOLVED by Chris
  2026-12-10 with his decision text; do not edit old rows.
- Existing tests that assert the missing-key ToolError: change them to the new behaviour only
  because Chris's decision reverses that rule; say which in the report (that is not weakening).

## Acceptance
`uv run just test` green, offline, fakes only. One commit.

## Do not touch
contracts.py, prompts, agent/, experiments/, other settings.yaml values, .env (never read it).
No real requests; do not run scripts/record_source_fixtures.py.

## Planned stop
One commit, report <= 10 lines.
