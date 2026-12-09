# Spec 2026-12-09 stream-a: gate error hygiene + revision-round tests (review follow-ups)

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-A, branch stream-a, at main 59f9444.

1. nodes.py:248 `_validation_message` (shared by Gate 1 and Gate 2): an unknown key's NAME is
   echoed ("sk-or-v1-SECRET: Extra inputs are not permitted"). Error messages must contain only
   known contract field names: replace unknown keys with a generic "unknown field" (no name).
   Extend both gates' secret tests to put the secret in a key as well as in a value.
2. Tests for a budget stop at budget_design and a designer failure on a revision round (n >= 1):
   assert status (BUDGET_EXHAUSTED / FAILED), that the writer runs, and which design the report
   keeps (document the expected behaviour in a D-number; do not change behaviour unless a test
   shows the report would be inconsistent, then stop and report).
3. Nits: move the None comment at test_gate2_graph.py:224 to the right case; gate2 builds the
   re-interrupt request with the constructor like Gate 1 (validated), not model_copy(update=...).

Acceptance: `uv run just test` green; no test weakened; offline. One commit.
Do not touch: contracts.py, prompts, settings.yaml, config.py, tools/sources/, experiments/.
Planned stop: one commit, report (max 10 lines).
