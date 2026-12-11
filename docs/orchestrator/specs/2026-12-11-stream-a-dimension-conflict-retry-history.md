# Spec 2026-12-11 stream-a: dimension conflict, retry with previous answer, replay repeats

Chris (2026-12-11). Contracts 1.0.5 (NoveltyOut.uncovered_dimension, NoveltyOut.dimension_conflict(),
quote sanity bound 2000) and judge.md v1.3 are on main. Do not touch contracts.py, prompts/,
benchmarks/, config/*.yaml, CLAUDE.md. One commit per item is fine.

## 0. Main is red (fix first, own commit)
tests/planner/test_bakeoff_script.py::test_model_override_affects_only_workers asserts
`d.critic.llm.model == SETTINGS.models.judge`; Chris set models.judge = gemini-3.5-flash-lite and
models.critic = gemini-3.1-flash-lite. The intended assertion is `SETTINGS.models.critic` (the critic
runs on models.critic). This is a correction, not a loosening; keep every other assertion.

## 1. Judge node: dimension conflict
- In nodes.py `_check_judgement`, after the quote check: `out.dimension_conflict()`; a non-None
  string is a problem line for the existing single judge retry (same path as quote problems).
- If the conflict survives the retry: keep the verdict (no forced flip), record it:
  - judge step_finished event metadata (e.g. `dimension_conflict: <text>`),
  - the e2e JSON written by scripts/run_planner_e2e.py.
  If NoveltyAssessment has no field for it (contracts frozen), carry it the way failed-quote reasons
  are carried today (event meta), and make it available to the critic (item 2) from the assessment's
  judgement (`assessment.judgement.dimension_conflict()` can be recomputed: prefer recomputing over
  new state).
## 2. Critic
A surviving conflict (recomputed from assessment.judgement) becomes a WARNING finding, target
assessment, not a blocker. Follow the critic_checks.py pattern; finding text names the conflict.
If docs/critic-checks.md (Chris) has no row for it, use a clearly named new check id and list it
under open issues for Chris to add to the table.

## 3. Readers of the dimension
scripts/replay_judge.py and scripts/run_bakeoff.py read `judgement.uncovered_dimension`. Keep the
reasoning-sentence parser only as fallback for stored pre-1.0.5 runs. Replay must still open old
checkpoints (it needs plans/literature/judge_context; make sure a stored pre-1.0.5 assessment
without uncovered_dimension does not break loading). Report rows add a "conflict after retry" column.

## 4. Judge retry carries the previous answer (open since 2026-12-10)
Retry messages: system | user (original judge_user) | assistant = the rejected NoveltyOut as JSON |
user = judge_retry.md rendered with {problems} (problems still spotlighted as today).
- Today the retry is `user + "\n\n" + judge_retry` (messages.py judge_retry_message, nodes.py ~601)
  through guarded_node_call(system, user). Extend the guarded call path to accept a message list
  (or a prior-turn argument) without changing other callers' behaviour.
- Budget guard: the per-attempt check must count the extra assistant message; phase_estimate_usd
  for judge must account for the retry prompt being larger (add the output cap llm.max_tokens to
  the retry attempt's prompt tokens).
- Chris swaps judge_retry.md to the "(above)" version in the same merge: placeholders stay
  {problems}; do not edit the prompt file. Tests must not depend on the shipped judge_retry text.
- If the first answer failed parsing (no NoveltyOut), there is no judge-level retry (unchanged).

## 5. replay_judge.py --repeats N
Add `--repeats N` (default 1): each (config, context) runs N times; cap check before every call as
today; rows carry the repeat number; per-config summary gives counts over all repeats
(dev-01 already_done k/n, dev-03 verdicts, conflicts surviving retry).

## Tests (offline)
Conflict -> retry with problem line; resolved by retry -> no record; surviving -> kept verdict,
event meta, critic warning (not blocker); retry message list order and roles; assistant message =
rejected answer JSON; budget estimate includes the larger retry prompt; replay reads the field and
falls back for old records; --repeats. `uv run just test` green. Never loosen a test.

Report: commits, files, how to check, open issues (incl. any critic-checks.md row needed).
