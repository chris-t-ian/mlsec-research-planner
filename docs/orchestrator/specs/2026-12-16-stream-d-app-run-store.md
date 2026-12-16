# Spec: stream-d, app uses the per-run replay store (2026-12-16)

## Goal
The Chainlit app records and replays demo runs with the per-run occurrence keys merged from
stream-a (7b75f2f): every literature round of a recorded run replays in the app.

## Background
Core now has `llm.open_run_store(settings)` (a `RunReplayStore` in record and replay mode, None
when off) and `llm_replay.commit_staged` unwraps it. The app still opens a plain staged store
per run (record) and passes no store in replay, so it uses plain keys: in replay every round
would get the round-1 answer. The scripts (run_planner_e2e.py, run_eval.py) already use
open_run_store; see them for the pattern.

## Task
1. In app/, replace the per-run store creation with `open_run_store(settings)` for both record
   and replay mode, one per run (per idea submission / handle_idea call), passed as `store=` to
   the model factories exactly where the staged store is passed today.
2. Keep the record-on-success behaviour unchanged: `commit_staged(store, completed=...)` only
   for COMPLETED, friendly RECORD_COMMIT_ERROR on any commit error.
3. Replay mode: no commit; a replay miss still ends the run through the existing replay-miss
   path.
4. Tests (offline, fake model): two app runs in one process each start at occurrence 1; a
   replay run gets one store per run; record path still commits only on COMPLETED; off mode
   passes None as before.

## Acceptance
- `uv run just test` green, no existing test loosened, test_architecture intact.
- Decision log entry in docs/decisions/stream-D.md.

## Do not touch
src/mlsec_planner/ (core), contracts.py, prompts, config/*.yaml, scripts/, benchmarks/, .env,
data/cache/llm_replay.sqlite3, CLAUDE.md, docs/autonomy.md, docs/handoff.md, .claude/.
No paid runs, no record mode.

## Planned stop
After acceptance, or if a core change is needed: stop and report.
