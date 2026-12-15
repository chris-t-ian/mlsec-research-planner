# Stream A: a failed recording run must not damage the demo cache (2026-12-15)

Base: main (worktree mlsec-planner-A, branch stream-a, fast-forwarded to main first).
Tier: free (caching / plumbing). Read docs/autonomy.md first.

## Problem
In record mode (`LLM__REPLAY_MODE=record`) `ReplayChatOpenAI._record` (src/mlsec_planner/llm.py:135)
writes each answer immediately with `INSERT OR REPLACE` (src/mlsec_planner/llm_replay.py:265).
Today two record runs failed on a provider 502 at the judge. Their planner answer replaced the
earlier planner entry with the same key, so the demo of that idea now follows the new path and
misses at the judge. A partial run damaged a working recording.

## Goal
Entries of a record run reach the shared store only when the run ends COMPLETED (or another
end state the demo can replay end to end; decide and log which). A failed, stopped or
budget-exhausted run leaves the store byte-for-byte unchanged and logs one WARNING naming the
number of discarded entries (no message content, no key).

Suggested shape (your call, log the decision): record into a per-run staging store (or an
in-memory buffer owned by the run), and commit to the shared store from the run's end point in
the scripts that record (scripts/run_planner_e2e.py; check run_eval.py and the app's record
path, if any) through one function in core. No module-level globals; dependencies injected.
Existing replay-store guarantees (WAL, write lock, retry, ReplayStoreError) stay.

## Acceptance
- Tests (offline, fakes): failed run -> store unchanged (same rows, same created_at) and WARNING;
  completed run -> all entries committed; same key recorded twice in one run -> last wins as
  today; replay mode unaffected; the existing llm_replay tests unchanged and green.
- `uv run just test` green in the worktree; no assertion loosened.
- Decision log entry in docs/decisions/stream-A.md.

## Do not touch
contracts.py, prompts/, config/ (settings.yaml), benchmarks/, app/ (if the app has its own record
path, report it; stream D adapts it), tools/sources/, CLAUDE.md, docs/autonomy.md,
docs/handoff.md, .claude/, data/cache/ (never write the real store in tests). No paid runs,
no network.

## Planned stop
After the commit(s) with tests green: report commit range, test counts, which end states
commit, and any other recording entry point found.
