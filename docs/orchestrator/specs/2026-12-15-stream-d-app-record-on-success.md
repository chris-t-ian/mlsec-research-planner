# Stream D: app recording commits only on a completed run (2026-12-15)

Base: main (worktree mlsec-planner-D, branch stream-d, fast-forwarded to main first).
Tier: free (UI / caching). Read docs/autonomy.md first.

## Context
Since the stream-a merge, core has `open_recording_store(settings)` (src/mlsec_planner/llm.py),
`commit_staged(store, *, completed)` (src/mlsec_planner/llm_replay.py) and
`build_graph_deps(..., replay_store=...)` (agent/planner/wiring.py). Scripts stage record-mode
answers and commit them only when the run ends `RunStatus.COMPLETED`. The app still records
directly: app/planner_chat.py:47 calls `build_graph_deps(settings, sink, path, retrieval)`
without a store.

## What to do
1. Per run in the app: `staged = open_recording_store(settings)` (None outside record mode),
   pass `replay_store=staged` to `build_graph_deps`.
2. At run end: `commit_staged(staged, completed=(final status is RunStatus.COMPLETED))`;
   `completed=False` on error, user stop, budget exhaustion, replay miss, or a session ended
   mid-run (Chainlit disconnect/stop, if the app has such a hook; report what exists).
3. A `ReplayStoreError` on commit: friendly message in the UI (no traceback, no key, no
   content), the run's report stays shown.
4. Only when staged is not None; replay and off modes unchanged.

## Acceptance
- Tests (tests/app/, fakes, tmp stores only, never data/cache): completed -> committed;
  failed / stopped -> nothing committed; commit error -> friendly line; off/replay -> no staging.
- `uv run just test` green; no existing assertion loosened; decision-log entry in
  docs/decisions/stream-D.md.

## Do not touch
src/mlsec_planner/** (incl. llm.py, llm_replay.py, contracts.py), prompts/, config/,
benchmarks/, CLAUDE.md, docs/autonomy.md, docs/handoff.md, .claude/. No paid runs, no network.

## Planned stop
After the commit with tests green: report commit, counts. Stop and report if core needs a change.
