# Spec: stream-a, replay key with per-run occurrence count (2026-12-16)

## Goal
Offline demo mode works again: a run recorded in record mode replays fully offline
(dev-01 and dev-03 reach Gate 2 and complete with zero network calls).

## Background (confirmed Dec 15, log ~21:00)
The literature worker sends the same first request in every literature round of a run
(routing.py:119-157: same sub_question; exclusions filter tool results only). Same request ->
same replay key -> `INSERT OR REPLACE` (and StagedReplayStore's dict) keeps only the last
round's answer. In replay, round 1 then gets round 2's answer, its tool calls differ, and the
follow-up call misses.
Your earlier fix 7c7110f (round/pivot text in the worker user message) was not merged: it is a
de facto worker-prompt change outside the autonomy section 4 process. It is reverted on
stream-a (a923da9); the branch is merged up to main (d0f6ca6).

## Chris's exception (2026-12-16)
For this one task you may edit `src/mlsec_planner/llm.py` and `src/mlsec_planner/llm_replay.py`
(plus their tests), and the two scripts `scripts/run_planner_e2e.py` and `scripts/run_eval.py`
for wiring. The exception ends with the merge. No prompt files, no contracts.py, no app/.

## Design (the reviewer's recommendation; deviate only with a reason in the decision log)
- The key of the n-th identical request within ONE run: n = 1 -> today's `request_key(...)`
  unchanged; n >= 2 -> a key derived from the base key and n (e.g. sha256 of
  `base + "#" + str(n)`). Existing first-use recordings stay valid.
- The occurrence counter is per run, never per process: the Chainlit app replays many runs in
  one process. Put it in a per-run object that the factories already receive (`store=`),
  e.g. a run-scoped wrapper around ReplayStore / StagedReplayStore used in BOTH record and
  replay mode. `open_recording_store` already gives one per run in record mode; add the
  equivalent for replay mode (e.g. `open_run_store(settings)`), and wire both into
  run_planner_e2e.py and run_eval.py. `store=None` must keep today's behaviour for callers not
  yet wired (the app: stream-d follow-up after this merge).
- Count an occurrence only when an answer is obtained: record = after a successful provider
  response is stored; replay = after a hit. A failed attempt (provider error, tenacity retry in
  llm.py:450) must not advance the counter, or record and replay diverge. A parse-level retry
  that re-sends the identical request does advance it (it got an answer); record and replay
  then see the same sequence.
- Thread/async safety: workers run in parallel. Counter updates under a lock. Two parallel
  identical requests in one run (same sub_question in two workers) are an accepted edge case:
  document it, do not engineer for it.
- Fallback models build separate models with other model names -> other keys; nothing to do.

## Acceptance
1. Unit tests (offline, fake model) that fail before the change:
   a. record mode, the same request twice in one run -> two distinct stored entries, the first
      under today's key;
   b. replay of that recording returns answer 1 then answer 2 in order;
   c. a failed attempt followed by a success records under occurrence 1, and replay hits;
   d. two runs in one process each start at occurrence 1 (per-run scope);
   e. store=None behaves exactly as before.
2. A graph-level test with the fake worker: two literature rounds with the same sub_question
   in record mode, then replay -> no replay miss.
3. Existing tests unchanged in meaning; `uv run just test` green.
4. Offline replay against the CURRENT cache (`LLM__REPLAY_MODE=replay SOURCES__DEMO_MODE=true`
   run_planner_e2e.py for dev-01, dev-03): report where it misses now. A miss at a round-2
   worker or later is expected (the current recordings lost those entries); it gets fixed by
   the re-record after the merge. Do not re-record (paid). Do not modify
   data/cache/llm_replay.sqlite3 (copy it if a tool might write).
5. Decision log entry in docs/decisions/stream-A.md.

## Do not touch
contracts.py, prompts/, app/, config/*.yaml, benchmarks/, .env, data/cache/llm_replay.sqlite3,
any paid script or record mode, CLAUDE.md, docs/autonomy.md, docs/handoff.md, .claude/.

## Planned stop
After acceptance 1-5 pass, or earlier if the fix needs another file outside the exception:
stop and report the cause and the proposed change.
Report: design, files, test count, replay result per idea against the current cache.
