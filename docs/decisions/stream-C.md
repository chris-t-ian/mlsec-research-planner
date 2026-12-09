# Stream C decision log

Format: date, question, options, choice, reason.

## Inventory 2026-12-09 (step 0, before any code)

Exists in `src/mlsec_planner/experiments/`: `loader.py` (ExperimentConfigError, `load_config`
skeleton), `estimate.py` (`compute_estimate(config)` skeleton), `runner.py` (`run(config, out_dir)`
skeleton), `cli.py` (argparse, `RUNS_DIR`, calls load_config then run), `mia_gen_lra.py`
(`run_mia_gen_lra(config, seed)` stub, Chris-owned), repo-root `run.py`.
Missing: `sae_feature_suppression.py`, `backdoor_poisoning.py`, `RunnerDeps`,
`EstimateCoefficients`. Configs: `configs/examples/mia_tvae_cpu.yaml`, `mia_tvae_paper.yaml`
(5 seeds each, validate). No SAE or backdoor example yet.

Strict xfails (all in `tests/experiments/test_experiments_skeleton.py`, parametrized
`test_skeleton_not_implemented`):
- `load_config`: removed in step 1.
- `compute_estimate`: removed in step 2.
- `run`: removed in step 3 (replaced by real runner tests with fake templates).
- `cli_main`: step 3 (CLI path tested with a fake template; the real CLI on a real MIA config
  still hits the Chris-owned NotImplementedError, handled as a friendly error).
- `run_mia_gen_lra`: stays (Chris-owned).
Other tests (`test_cpu_example_validates`, `test_paper_example_validates`, `test_run_py_help`)
pass today. `tests/contracts/test_experiment_configs.py` covers the schemas; untouched.
`tests/test_legacy_isolation.py` imports experiments.cli, mia_gen_lra, estimate: must keep working.

## Decisions

### C1: EstimateCoefficients and non-MIA templates
- Date: 2026-12-09
- Question: how to estimate without owning per-unit numbers; what for SAE/backdoor?
- Options: (1) defaults in code; (2) injected model without defaults; (3) invent SAE formula.
- Choice: (2). Fields: per-generator sec/epoch/1k rows, attack sec/target, GPU USD/h,
  local CPU-hour limit, plus `cpu_regime_max_members` for the CPU-regime warning (also a
  number only Chris can set). SAE/backdoor return 0 hours with needs_gpu (SAE) and an explicit
  "not estimated" warning. gpu_usd_per_hour is accepted but unused until a GPU template runs.
- Reason: spec says no invented numbers; a fabricated SAE cost model would be one.

### C2: Run directory format
- Date: 2026-12-09
- Question: shape of seed, git_hash, metrics.json; failure handling.
- Choice: `seed` = JSON list; `git_hash` = `<hash> clean|dirty`, `<hash> unknown`, or `unknown`;
  `metrics.json` = {status: complete|failed, metrics: {"<seed>": {...}}, error?}. A failing seed
  writes status "failed" plus completed seeds, then raises SeedFailedError (which wraps any
  Exception). Metric values must be finite numbers, else the seed fails (allow_nan=False).
  Files are written atomically (tmp + replace). CLI returns 1 with a message on stderr; main()
  takes `deps` and `runs_dir` for tests. An existing empty out_dir is accepted.
- Reason: spec asks for no half-written files and no aggregation; no new thresholds.
- Also: the run_mia_gen_lra stub message now reads "Chris-owned: ..." as the spec requires.

### C3: Example configs for stub templates
- Date: 2026-12-09
- Question: values for the SAE and backdoor examples without inventing facts.
- Choice: only values inside contract bounds; `sae_release: gpt2-small-res-jb`, layer 6,
  feature_ids [1, 2] are marked as placeholders for Chris in the file header. Both are
  schema examples, not runnable.
- Reason: spec requires one example per template with 5 seeds; no thresholds changed.

### C4: Seed failure details go to runs/<id>/run.log only
- Date: 2026-12-09
- Question: where do exception text and traceback of a failed seed go (Chris decision)?
- Options: (1) log everything via the module logger (reaches stderr through the root handler);
  (2) filter on the root handler (config.py, not ours); (3) dedicated non-propagating logger.
- Choice: (3). `runner.run` attaches one FileHandler for `runs/<id>/run.log` to
  `mlsec_planner.experiments` (progress lines) and to `mlsec_planner.experiments.run_log`
  (propagate=False; exception text and traceback). The handler is removed and closed in
  `finally`. stderr shows `error: Seed N failed: <Type>. Details in <path>/run.log`; the
  module logger record on stderr carries only seed and exception type. config.py untouched.
- Trade-off (earlier fix d0df42e): exception text no longer appears on stderr or in
  metrics.json; the "Chris-owned: <what>" message of the MIA stub is therefore only in run.log,
  stderr shows `NotImplementedError`. One test assertion moved from caplog to run.log
  (`"boom" in caplog.text` -> `"boom"` in run.log) because details no longer propagate.
- Run dir now: config.yaml, metrics.json, seed, git_hash, run.log.
