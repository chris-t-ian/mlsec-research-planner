# Spec 2026-12-14 stream-d: show replay misses from the core signal (free)

Core (merged) now marks a node's single step_finished event with metadata
{FAILURE_KEY: FAILURE_REPLAY_MISS} (constants in src/mlsec_planner/events.py; other LLM
failures carry FAILURE_LLM_ERROR). Planner, judge and designer misses end the run FAILED. A
literature worker miss does NOT fail the run: the worker returns without findings and the run
continues with less literature.

Do:
1. The app's ProgressSink (or equivalent) records whether any step_finished in this run carried
   failure == replay_miss (per run, no shared state across sessions).
2. Run end: if the run is FAILED and a replay miss was seen, show the existing replay-miss line
   (app/demo_mode.py) instead of the generic failure line.
3. If the run finished but a worker had a replay miss, add one line to the run end: part of the
   literature search was not recorded for demo mode, so the result rests on fewer sources.
4. The step itself in the progress view shows "not recorded for demo mode" instead of a generic
   error mark, if the step view shows failures today.
5. Tests offline: FAILED + miss -> miss line; FAILED + llm_error -> generic line; finished +
   worker miss -> extra line; no miss -> unchanged output; two sessions do not share the flag.
   Also add the missing handle_idea header tests for replay_mode off and record (review nit).
Do not: touch src/, settings, prompts, the 8 HELD security tests.
Acceptance: `uv run just test` green; report max 6 lines.
