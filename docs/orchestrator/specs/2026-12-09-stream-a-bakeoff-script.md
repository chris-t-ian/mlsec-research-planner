# Spec 2026-12-09 stream-a: worker bake-off script (queue item 6). Write and test, do NOT run.

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-A, branch stream-a, at main 77a461f.

## Goal
`scripts/run_bakeoff.py` runs the planner graph on the dev ideas in
`benchmarks/novelty/dev.yaml` (read-only) once per candidate worker model and writes a results
table for the walkthrough. Chris gives the go and the candidate list; the script never runs in
tests or by the orchestrator without that go.

## Behaviour
- CLI: `--models <id>[,<id>...]` (required, no default list: candidates are Chris's choice),
  `--ideas dev-01,...` (default all dev ideas), `--budget-per-run <usd>` (required),
  `--max-total <usd>` (required), `--sources` (same as e2e), `--out runs/bakeoff/<timestamp>/`.
- The candidate model replaces only the worker model for that run, in memory (settings copy),
  with `planner.use_fallback_model` forced off for the run. Never write config/settings.yaml.
  Planner, judge and critic models stay as configured. A model without a price in
  `models.prices` is refused before any call (reuse the existing startup check; do not add
  prices).
- Before starting: refuse if n_models * n_ideas * budget_per_run > max_total.
  During the run: stop when the measured cumulative cost would exceed max_total.
- Auto-approve Gate 1 like the e2e script. Reuse `wiring.build_graph_deps` and the e2e
  `run_graph` helpers; one infra per run, closed in `finally`.
- Per (model, idea) record: verdict, label (`expected_verdict`, `acceptable_verdicts`),
  verdict_ok, cited IDs, expected_ids found among cited IDs with a verified quote
  (score = verdict in acceptable_verdicts AND >= 1 expected_id cited with a verified quote,
  as in the benchmark format), number of verified / failed quotes, JSON-schema validity
  failures of worker outputs, tool-call errors (count + kinds), sources_ok/failed, status,
  cost and tokens per node (from LLMCalls), wall time. One JSON per run plus `summary.json`
  and `summary.md` (one row per model: score, verdict accuracy, expected found, schema
  failures, tool errors, mean cost). A run failing for one model/idea is recorded and the
  bake-off continues.
- Results path is git-ignored like runs/.

## Acceptance
- Tests in tests/planner/ with fake LLM clients and fake sources (no network, no paid call):
  model override affects only workers; fallback forced off; budget pre-check refuses;
  cumulative stop works; per-run failure recorded and loop continues; scoring function
  unit-tested (verdict right but no verified expected quote -> not scored; expected id cited
  with failed quote -> not scored); summary.md rendered; unknown model / missing price refused.
- benchmarks/ unchanged (test that the script never writes there).
- `uv run just test` green; no test weakened.

## Do not touch
contracts.py, prompts, tools/sources/, experiments/, benchmarks/, CLAUDE.md, docs/handoff.md,
config/settings.yaml (model IDs and prices especially), pyproject.toml/uv.lock.
Never run the script or any paid call.

## Planned stop
One commit, green: final report (max 15 lines) incl. the exact command Chris would run.
