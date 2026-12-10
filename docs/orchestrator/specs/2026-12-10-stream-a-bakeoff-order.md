# Spec 2026-12-10 stream-a: bake-off run order and block-wise cap (Chris decision)

Chris 2026-12-10 (verbatim): "option 1, with conditions. Up-front worst-case check becomes a warning.
Run order: repeat-major rounds (round 1 = all ideas x all models, then round 2); within a round,
idea-major with models innermost (idea1: A,B,C,D; idea2: A,B,C,D; ...). The cap check runs
before each idea block (needs measured spend + 4 x $0.15 <= $1.50); if it fails, stop there,
so every model always has the same completed (idea, repeat) set. summary.md states how many
complete rounds and idea blocks ran."

## Goal (scripts/run_bakeoff.py)
1. Up-front worst-case check (check_budget, ~:327/:724): warning, not exit 2 (dry-run prints it).
   Missing prices / bad params / clash notes unchanged.
2. Loop order: for repeat in 1..R: for idea in ideas: for model in active models (clash-skipped
   models excluded). The block cap check runs before each (repeat, idea) block:
   measured spend + n_active_models x budget_per_run <= max_total (micro-USD), else stop the whole
   bake-off there. Remove the per-run cap check inside a block (a block always completes);
   a run that raised is still charged its full budget in `spent`.
3. summary.md + summary.json: complete rounds, idea blocks run (total and in the last partial
   round), stop reason ("cap" / "done"), and every model's completed (idea, repeat) set is
   identical (assert in code; test).
4. Dry-run: prints the order, block count, per-block worst case, and how many blocks fit under the
   cap at worst case (warning, not an error).
Tests (fake runner, no calls): order exactly as specified; cap stop before a block leaves equal
sets; raised run charged; clash-skipped model excluded from the block cost; summary fields.
Acceptance: `uv run just test` green, offline, no test weakened (tests asserting the old per-run
order/stop change because Chris changed the rule; name them). Do not touch contracts.py, prompts,
settings.yaml, config.py, sources, experiments, benchmarks. One commit, D-number, report <= 8 lines.
