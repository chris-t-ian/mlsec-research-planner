# Stream A: scripts catch every commit error; docstring for reserved slots (2026-12-15)

Base: main (worktree mlsec-planner-A, branch stream-a, fast-forwarded to main first).
Tier: free (plumbing). Read docs/autonomy.md first.

1. scripts/run_planner_e2e.py:297 and scripts/run_eval.py:262 catch only ReplayStoreError around
   the record commit. commit_staged can also raise sqlite3.OperationalError (non-lock, re-raised
   by ReplayStore._retrying) or OSError (mkdir in _init). Same fix as the app (stream-d a2baae3):
   catch Exception for the commit, ERROR log with exc_info server-side, one friendly line, outputs
   (state JSON, report, eval records/summary) still written, exit code unchanged. Tests with
   sqlite3.OperationalError("disk I/O error") and OSError in both scripts: outputs exist, friendly
   line, no traceback on stdout/stderr, no exception text in the printed line.
2. Reviewer nit (option A merge): the `build_judge_context` docstring (agent/planner/nodes.py
   ~499-509) still describes plain score ranking; mention the K reserved external slots
   (external_rank.EXTERNAL_RESERVED_SLOTS) and the fallback. Docstring only.
3. Optional nit: tests/planner/test_e2e_script.py asserts `main() in (1, 130)` for both
   parametrized cases; assert 1 for RuntimeError and 130 for KeyboardInterrupt separately.

Acceptance: `uv run just test` green; no existing assertion loosened (item 3 tightens one);
decision-log line in docs/decisions/stream-A.md.

Do not touch: llm.py, llm_replay.py (exception ended), contracts.py, prompts/, config/,
benchmarks/, app/, tools/sources/, CLAUDE.md, docs/autonomy.md, docs/handoff.md, .claude/.
No paid runs, no network.

Planned stop: after the commit with tests green: report commit, counts.
