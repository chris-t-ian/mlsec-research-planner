# Spec 2026-12-09 stream-c: traceback to runs/<id>/run.log (Chris decision)

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-C, branch stream-c, tip c341ad2.
Do not merge/rebase main (main holds revert 9c2eb03; the orchestrator re-merges).

## Chris's decision
On a real `python run.py --config ...` seed failure, stderr shows only one friendly line, e.g.
`Seed 2 failed: RuntimeError. Details in runs/<id>/run.log`. The full traceback and exception
text go to `runs/<id>/run.log` via a file handler attached by the experiments package for the
duration of the run. No change to config.py.

## Requirements
- runner.run attaches a FileHandler for `runs/<id>/run.log` (on the experiments logger,
  e.g. `mlsec_planner.experiments`) when the run dir is created and removes/closes it in
  `finally`, so nothing leaks into other tests or later runs. Seed failure: traceback logged only
  to the run log; the record that reaches stderr (root handler from configure_logging) must not
  contain the exception text or traceback. Pick a clean mechanism (e.g. exception details logged
  on a dedicated logger with propagate=False that only has the file handler) and log the choice
  in docs/decisions/stream-C.md.
- cli.py friendly message names the seed, the exception type and the run.log path.
- run.log listed in the run dir docs/decision log alongside config.yaml, metrics.json, seed,
  git_hash.
- Also log the earlier fix's trade-off (exception text no longer on stderr; "Chris-owned" note
  only in the log) in docs/decisions/stream-C.md.

## Acceptance
- Test through the real entry path with real logging configured (configure_logging("INFO") in
  a test that restores root logger level/handlers afterwards, e.g. via fixture): a fake template
  raising RuntimeError("secret-value-123") -> exit 1, stderr has seed, type and run.log path,
  stderr has neither "secret-value-123" nor "Traceback"; run.log has both.
- Test: after run() returns or raises, no handler remains attached (count handlers before/after).
- `uv run just test` and `uv run pytest tests/experiments tests/sources -q` green. No test
  weakened.

## Do not touch
config.py, tools/sources/, tests/sources/, agent/, contracts.py, settings.yaml, prompts,
benchmarks/, CLAUDE.md, docs/handoff.md, pyproject.toml/uv.lock.

## Planned stop
One commit (plus decision log), green: final report (max 15 lines).
