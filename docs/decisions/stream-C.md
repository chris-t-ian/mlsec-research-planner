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
