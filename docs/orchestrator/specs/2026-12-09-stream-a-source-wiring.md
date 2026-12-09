# Spec 2026-12-09 stream-a: wire external sources + OpenRouter usage script (queue item 3)

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-A, branch stream-a.
Precondition: stream-b merged into main and stream-a rebased onto main (orchestrator does this
before delegating). Do not start if `src/mlsec_planner/tools/sources/factory.py` is missing.

## Goal
1. e2e runs (and the graph's production wiring) use all four sources: local KB, arXiv,
   Semantic Scholar, OpenAlex. Call `build_infra(settings)` and
   `build_source_clients(infra, retrieval)` exactly ONCE per run and pass the same client
   instances to every literature worker (`LiteratureWorkerDeps.sources`). The LocalKB lock only
   protects a shared client, so per-worker construction is a bug.
2. `scripts/openrouter_usage.py`: load OPENROUTER_API_KEY through the existing settings loader
   (`mlsec_planner.config.get_settings()`; never read .env directly), call
   `GET https://openrouter.ai/api/v1/key`, print only `usage` and `limit` (and limit_remaining
   if present). Never print, log or include the key in an error message. Goes through a small
   wrapper with timeout, tenacity retries (exponential backoff with jitter) and a typed error,
   with an injectable HTTP client (httpx transport) so the test is offline.

## Files to touch
- `src/mlsec_planner/agent/` (where GraphDeps / worker deps are assembled; add a helper such as
  `build_graph_deps(...)` or extend an existing builder if one exists) and its tests.
- `scripts/run_planner_e2e.py`: replace the LocalKB-only `sources = [...]` with the factory;
  close the infra (`infra.close()`) at the end of the run, also on failure.
  Add `--sources` option (default all; e.g. `--sources local_kb` for offline-ish runs) only if
  cheap; log the choice in your decision log.
- `scripts/openrouter_usage.py` + `tests/scripts/test_openrouter_usage.py` (or the existing
  test location for scripts).
- `docs/decisions/stream-A.md`.

## Acceptance
- Test: building deps for a run with 3 sub-questions yields 3 workers sharing identical client
  objects (`is` identity) and exactly one `build_infra` call (spy/fake factory).
- Test: e2e wiring closes the infra on success and on exception.
- Test: the usage script with an `httpx.MockTransport` prints usage/limit; the fake key string
  never appears in stdout, stderr or log records (assert on captured output and caplog);
  HTTP 401/5xx/timeout -> friendly message, non-zero exit, no traceback.
- Demo mode (`sources.demo_mode`) still works: no network in tests.
- `uv run just test` green; no test weakened; test count only goes up.
- Do NOT run the e2e script or the usage script against the real API (the orchestrator does that).

## Do not touch
contracts.py, prompt files in agent/planner/prompts/, tools/sources/ (Stream B: if the factory
needs a change, stop and report), benchmarks/, CLAUDE.md, docs/handoff.md, config/settings.yaml
model IDs and prices (adding keys under `budget:`/`planner:` only if unavoidable, log it),
pyproject.toml/uv.lock.

## Planned stop
After both parts are committed (one commit each) and green: final report (max 15 lines).
