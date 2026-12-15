# Stream A: open test follow-ups from earlier reviews (2026-12-15)

Base: main at f07b270 (worktree mlsec-planner-A, branch stream-a, already at main).
Tier: free (tests). Read docs/autonomy.md first.

## Goal
Close test gaps the reviewer noted on merged work. Tests only, plus a code fix only if a
new test exposes a real bug (then stop rule: report before changing behaviour beyond
the fix).

1. Designer revision input (review of 7f57a08, Dec 14): tests in
   tests/planner/test_designer_node.py for
   a. revision > 0 with `state["design"]` None: no previous_design block, no crash, design
      produced as on revision 0 (or whatever the node does today, asserted explicitly);
   b. revision > 0 with a previous ExperimentDesign whose `config` is None: the block shows
      the design text without a config and FIXED_FIELDS handling does not fail.
2. Failed replay recording log (review of dfc2eec): extend
   tests/planner/test_llm_replay.py::test_failed_recording_is_logged_not_silent (or add a
   sibling test) so it asserts the ERROR record and its formatted exc text contain neither
   the API key value nor the message content. Do not narrow the broad `except Exception` in
   src/mlsec_planner/llm.py:140 (deliberate: the paid answer must still be returned).
3. Targeted search: one test that a `targeted_search` term containing spotlight delimiter
   text or "ignore previous instructions" reaches the second judge pass only inside the
   passage spotlighting (if not already covered; say so if it is).

## Acceptance
- `uv run just test` green in the worktree; no existing assertion loosened or removed.
- Decision log entry in docs/decisions/stream-A.md.

## Do not touch
contracts.py, prompts/, config/, benchmarks/, app/, tools/sources/, CLAUDE.md,
docs/autonomy.md, docs/handoff.md, .claude/. No paid runs, no network.

## Planned stop
After the commit(s) with tests green: report commit range, test counts, and any bug found.
