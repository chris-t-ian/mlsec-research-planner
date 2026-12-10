# Spec 2026-12-10 stream-a: prompt validation at graph build, O3 claim length (Chris decisions)

Worktree mlsec-planner-A at main 208021d.
Chris, O3 review decisions (2026-12-10):
- Fix 1 (marker only under Warnings): done in 3b92911, keep.
- Fix 3: a claim must be >= 20 chars AFTER normalize_for_quote_match (replaces "non-empty").
- Fix 2 changed: a test renders ALL real prompt files (PromptFiles() defaults) with dummy values
  for their placeholders; additionally validate all prompts at graph build (fail fast, like the
  missing-prices startup check). A render error at runtime is NOT converted to "overclaiming
  check failed": remove that catch from overclaim.py (keep the tokenizer failure path only if
  it is not a prompt error; decide and log).

## Goal
1. Startup validation: at graph build (build_graph_deps or builder), load every prompt the
   built graph will use and render it with dummy values; a missing file, unknown or missing
   placeholder raises a typed config error with a friendly message naming the prompt file
   (never its contents). Only prompts of enabled nodes (design_enabled off -> designer/critic
   prompts not required? decide: Chris said "all prompts"; validate all shipped prompts
   unconditionally unless that breaks a flag-off configuration; log as D-number).
2. Test: parametrized over every real prompt file; renders with dummy values; fails if a
   placeholder in code and file disagree.
3. overclaim.py: claim length bound applied after normalize_for_quote_match (>= 20, <= 300?
   keep the upper bound on the raw claim as before unless Chris's rule implies otherwise; log).
   Remove the runtime catch that turns prompt errors into the failed marker; update its test.
4. Keep the marker carrier: contracts 1.0.3 (CriticReport.overclaim_status) is pending Chris.

Acceptance: `uv run just test` green, offline, no test weakened (the catch test changes because
Chris reversed that behaviour; name it). Do not touch contracts.py, prompts, settings.yaml,
config.py, tools/sources, experiments. No paid calls. One commit, D-number, report <= 10 lines.
