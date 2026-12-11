# Spec 2026-12-11 stream-a: offline judge replay script + bake-off judge failures

Owner of decisions: Chris (2026-12-11). Two independent parts, one commit each, in the stream-a
worktree. Do not touch contracts.py, prompts/, benchmarks/, config/*.yaml, CLAUDE.md.

## Part 1: scripts/replay_judge.py (judge node only, on stored judge contexts)

Purpose: compare judge prompt versions and judge models on identical judge contexts, without
re-running planner, workers or retrieval.

Inputs
- `--context PATH` (repeatable): a run checkpoint `*.checkpoints.sqlite` (e.g. under
  runs/bakeoff/<ts>/). Open it READ-ONLY (sqlite URI `file:...?mode=ro`, SqliteSaver with the
  serde from agent/planner/checkpoint.py `_make_serde`, no `setup()`); never write to it. Use the
  latest checkpoint's channel_values: `plans`, `literature`, `judge_context`, `idea`. Skip (with
  a reason in the report) a checkpoint without plan or judge_context.
- `--config PROMPT_PATH:MODEL_ID` (repeatable): a judge.md file and a judge model ID. For each
  config build a temporary prompts directory = copy of the shipped prompts/ with judge.md
  replaced by PROMPT_PATH, and use `PromptFiles(directory=tmp)`; run the existing prompt
  validation (prompt_check) on it. MODEL_ID must have an entry in models.prices (ConfigError
  otherwise, friendly message).
- `--max-total USD` (required): cumulative cap over all calls. `--out PATH` (Markdown),
  `--dry-run` (prints contexts x configs, idea id per context, worst-case per call and total;
  no LLM call, no write).
- Benchmark matching: idea text -> benchmarks/novelty/dev.yaml item (reuse match_item from
  scripts/replay_judge_context.py or move it to a shared helper in the script; do not change
  benchmark files).

Execution
- Call the real `judge_node` (nodes.py) with JudgeDeps whose judge LLM is built through the
  normal llm.py/wiring path for MODEL_ID (role judge), state = stored state with `llm_calls`
  emptied and `budget_usd` = remaining cap. Same quote check, same one judge retry with
  judge_retry.md as in the graph. No other node, no source/network call besides OpenRouter.
- Order: config-major, contexts innermost. Before each call: measured spend + worst-case judge
  phase estimate (phase_estimate_usd(..., "judge") with this config's deps) <= --max-total,
  else stop and record the stop reason. Measured spend = sum of LLMCall costs returned.
- A failed call (validation, provider) is a row with status and error kind, not a crash.

Report (Markdown, also JSON next to it)
- One row per (config, context): context file, idea id, verdict, verdict acceptable (yes/no),
  "Uncovered dimension" sentence (the sentence of assessment.judgement.reasoning that starts
  with "Uncovered dimension:"; "(missing)" if absent), quotes verified / failed with each failed
  quote's reason if available, judge_retries, status, cost USD.
- Per config: count of dev-01 contexts with already_done, dev-03 verdicts, total cost.
- Footer: measured total, cap, stop reason.

Tests (offline, fake LLM, tmp sqlite checkpoint written by the test): read-only open (file mtime
and bytes unchanged), prompt override is used (fake LLM sees the override text), cap stop before a
call that does not fit, failed call becomes a row, "Uncovered dimension" extraction incl. missing,
dry-run makes no call. `uv run just test` green.

## Part 2: run_bakeoff.py: judge validation failures are not worker failures

Chris: runs that ended without a verdict because of judge validation are counted as judge
failures, not against the worker model.
- A run is a judge failure when the judge node ran (per_node has "judge") and no assessment was
  produced with status failed (judge output failed validation / parse after retries). Record it
  in RunRecord (e.g. `judge_failed: bool`).
- summary.md / summary.json: new column "judge failures" per model. Verdict accuracy and
  judge-citation score use n = runs minus judge failures (show n). Schema validity, tool errors,
  expected retrieved and cost still count all runs.
- `--summarize-only DIR`: rebuild summary.md/summary.json from the stored per-run JSON records in
  DIR without any call. For older records without the new field derive it: status "failed",
  verdict null, "judge" in per_node.
- Tests offline. `uv run just test` green.

Report back: commits, files, how to check, open issues.
