# Spec 2026-12-09 stream-c: runner plumbing (queue item 5)

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-C, branch stream-c, base main 9e3c94d.

## Goal
Make `python run.py --config configs/<id>.yaml` work end to end as plumbing: load + validate a
config, estimate compute, run every seed through the template's hand-written function, write
`runs/<id>/`. The MIA core (splits, generator training, Gen-LRA scoring, metrics) stays with
Chris: `run_mia_gen_lra` keeps raising NotImplementedError("Chris-owned: ...").

## Steps (one commit each, `uv run just test` green after each)
0. Inspection, no code: read `src/mlsec_planner/experiments/*`, `run.py`, `configs/examples/*`,
   `tests/experiments/test_experiments_skeleton.py`, `tests/contracts/test_experiment_configs.py`,
   contracts.py section "Experiment configs". Create `docs/decisions/stream-C.md` with a short
   inventory (what exists, which xfails exist, which belong to which step) and commit it.
1. `loader.load_config(path)`: read YAML (safe_load only), validate as `contracts.ExperimentConfig`
   (discriminated on `template`), refuse templates with RUNNABLE = False. Every failure
   (missing file, YAML error, validation error, not runnable) -> `ExperimentConfigError` with a
   user-safe message (field names, no stack trace, no file contents beyond field names).
   Add a separate `validate_config(path)` (or flag) that validates without the RUNNABLE check, so
   stub-template example configs can be schema-tested.
2. `compute_estimate(config, coeffs)`: deterministic formula structure only. All per-unit
   numbers (seconds per epoch per 1k rows per generator, attack seconds per target, GPU $/h,
   CPU-hours limit for runnable_locally) are Chris-owned and NOT measured yet
   (TODO(Chris) in MIAGenLRAConfig docstring). Therefore: take them as an injected Pydantic
   model `EstimateCoefficients` with NO default values; tests pass fake coefficients.
   Write a proposal for default values and their source to
   `docs/proposals/stream-c-estimate-coefficients.md` (in the worktree), marking every number
   as "to be measured by Chris". `basis` explains the formula; `warnings` flags sizes beyond
   the CPU regime and non-runnable/GPU templates (needs_gpu for SAE).
3. `runner.run(config, out_dir, deps)`: dependency-injected template registry
   (`RunnerDeps` with template name -> callable(config, seed) -> dict[str, float]), so tests use
   fakes. Refuse an existing non-empty out_dir. Write `config.yaml` (as validated, round-trips
   through load_config), `metrics.json` (per-seed metric dicts keyed by seed; no aggregation
   statistics: those are Chris-owned), `seed` (the seeds list), `git_hash` (commit hash plus a
   dirty flag; unknown -> explicit "unknown", never crash). If a seed raises, write what exists
   plus a status field and re-raise a typed error; never leave a half-written file silently.
   Progress via logging only (no print in core). cli.py: friendly errors, exit code != 0.
4. Stub templates: `sae_feature_suppression.py` and `backdoor_poisoning.py` with the same
   signature as run_mia_gen_lra, raising NotImplementedError("Chris-owned: ..."). Nothing GPU
   imported (SAELens must not be imported at all).
5. `configs/examples/`: keep the two MIA examples; ensure one example per template, every
   example with exactly 5 seeds, all passing schema validation (test it). Seeds and sizes must
   be inside the contract bounds; do not invent new thresholds.

## Acceptance
- `uv run just test` green; test count only goes up; xfail(strict) markers removed only for
  behaviour now implemented; remaining xfails listed in the final report.
- Tests offline, fast, no training. runner test runs run.py's CLI path with a fake template
  in a tmp dir and checks all four files.
- tests/test_architecture.py untouched and green.

## Do not touch
contracts.py, llm.py, agent/, tools/sources/, benchmarks/, CLAUDE.md, docs/handoff.md,
config/settings.yaml (shared file: if you need a key, stop and propose it), prompt files,
pyproject.toml / uv.lock (if a dependency is missing, stop), legacy modules listed in your
agent file. Never implement MIA logic (splits, scoring, metrics, generator training).

## Planned stop
After step 5, final report (max 15 lines). Stop early for rules (a) to (d), and if
compute_estimate cannot be written without picking numbers.
