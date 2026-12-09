# Spec 2026-12-09 stream-b: fixes from review of 137e906 / 2c5eb3f

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-B, branch stream-b (tip 2c5eb3f).
Do not rebase or merge main; the orchestrator merges (no conflicts expected).

## Fixes (one commit each)
1. settings.yaml `sources.semantic_scholar.max_retry_after_s`: back to 60. Chris decided "more
   patient S2 retries"; the "~2 min worst case" target in the previous spec was the orchestrator's
   and is dropped. Keep max_retries 6. Update the decision log: worst case with Retry-After 60 is
   6 x 60 s = 360 s per S2 call; record that this is accepted.
2. `_http.py:152-157` fail-fast branch (Retry-After above the cap): call `limiter.defer(...)` for
   the advertised Retry-After (capped at a sane maximum, e.g. max_retry_after_s * 2, and log the
   choice) before failing, so other workers stop hitting S2 during the server's back-off. Test it.
3. `arxiv.py:121` relaxed query: if the relaxed request returns an error (timeout, 5xx, demo-mode
   cache miss), return the strict response (0 papers, no error) instead, and log the relaxed
   failure at warning. Tests: relaxed timeout -> strict empty result without error; demo mode with
   only the strict query cached -> empty result without error.
4. `arxiv.py:33 _DROP`: also drop generic words in the relaxed OR query (at least: via, against,
   using, use, based, model, models, data, attack, attacks, method, approach, study). Only the OR
   query; the strict AND query keeps its current terms. Log the list. Test that an OR query built
   from "model extraction via side channels in transformer APIs" omits them.

## Acceptance
`uv run just test` green after each commit; no test weakened; ruff clean.

## Do not touch
config.py, contracts.py, agent/, experiments/, settings.yaml outside `sources:`, prompts,
benchmarks/, CLAUDE.md, docs/handoff.md, pyproject.toml/uv.lock. No network, no fixture recorder.

## Planned stop
After the four commits: final report (max 15 lines).
