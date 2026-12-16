# Spec: stream-a, diagnose and fix the offline demo replay miss (2026-12-15)

## Problem
The demo cache was re-recorded today for dev-01 and dev-03 (record mode, both runs COMPLETED,
18 and 17 entries committed to data/cache/llm_replay.sqlite3). An offline replay of the same
ideas fails:

    LLM__REPLAY_MODE=replay SOURCES__DEMO_MODE=true uv run python scripts/run_planner_e2e.py \
      --idea-id dev-01 --budget 0.15 --auto-gate1 approve --auto-gate2 approve

- planner call: hit. Source tool results in round 1 are identical to the recording (same
  queries, same paper/passage counts).
- Every literature_worker in round 1: `llm_calls: 2, failure: replay_miss`, i.e. the worker's
  call after its tool results (ToolMessages) misses.
- Later the judge misses too (possibly only a consequence of the round-1 worker failures
  changing the literature; check this).
Logs: /private/tmp/claude-501/s/055218511939/scratchpad/replay-dev-01.log, replay-dev-03.log
(replay) and e2e3-dev-01.log, e2e3-dev-03.log (the recording). Same for dev-03.

## Task
1. Find why the request key differs between record and replay for the worker's follow-up call.
   Likely suspects: something nondeterministic in the ToolMessage content (ordering of
   passages/papers, float scores, timestamps, cache-age fields, set iteration), in tool_call ids,
   or a difference between live and demo-mode source results that the counts don't show. Prove the
   cause by comparing the canonical request payloads (llm_replay.request_key input) from a
   replay against the stored keys; do not guess.
2. Then check whether the judge miss persists once the workers hit.
3. Fix the cause in your own directories (src/mlsec_planner/agent/) and add a unit test that
   fails before the fix (e.g. two builds of the same worker request produce the same key).
   If the fix needs llm.py, llm_replay.py or tools/sources/: STOP and report the cause and the
   proposed change; do not edit those files.
4. If the fix changes request keys, the existing recordings become stale. Do NOT re-record (that
   is a paid run). Report it; the orchestrator asks Chris.

## Rules
- Replay mode with SOURCES__DEMO_MODE=true makes zero network calls and costs nothing: you may
  run it as often as needed. Never run record mode or any paid call.
- Do not modify data/cache/llm_replay.sqlite3 (read-only queries are fine; copy it first if a
  tool might write). Never read .env.
- `uv run just test` green at the end. Decision log in docs/decisions/stream-a.md.
- Report: cause (with evidence), fix, test, whether keys changed, replay result for dev-01 and
  dev-03 after the fix.
