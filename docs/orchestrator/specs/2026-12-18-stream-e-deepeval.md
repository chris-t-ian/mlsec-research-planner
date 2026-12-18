# Spec: Eval C, DeepEval metrics (stream E1), 2026-12-18

Goal: offline-built, test-covered DeepEval scoring of stored eval runs. The orchestrator starts the
paid run later through `scripts/paid_run.py`; this package makes NO paid call and NO network call.

## Inputs
- A run directory from `scripts/run_eval.py` (example: `runs/eval/20261215-175631/`): per-run JSON
  records `<item>__r<n>.json` and LangGraph checkpoints `eval-<item>-r<n>-<ts>.checkpoints.sqlite`
  (final graph state: writer report, judge context / quoted passages, tool calls).
- `benchmarks/novelty/dev.yaml` for labels if a metric needs them. NEVER open
  `benchmarks/novelty/test*.yaml` or `benchmarks/novelty/critics/planted_o3_heldout.yaml`.
- Model: `models.eval_judge` from `config/settings.yaml` (never hardcoded), prices from the same file.

## Metrics (handoff section 12, eval C; G-Eval verdict rubric is DROPPED)
1. Faithfulness: actual_output = the writer's Markdown report (or its claim section if a clean
   split exists), retrieval_context = the passages the judge saw / the verified quotes.
2. Contextual precision: DeepEval needs `expected_output`. Find out whether dev.yaml has something
   usable (expected verdict, expected paper ids). STOP RULE: if a sensible expected_output would need
   new ground truth, do NOT invent one: implement it only if it can be built from existing labels,
   otherwise leave it out and explain options in the report.
3. Tool correctness (deterministic, no LLM): tools_called from the state. Same stop rule for
   expected_tools.

## Build
- Pure module `src/mlsec_planner/benchmark/deepeval_cases.py`: build DeepEval-independent test case
  data (pydantic models) from record + checkpoint. No deepeval import here.
- `scripts/run_deepeval.py`: CLI `--run-dir DIR [--ideas ...] --max-total USD [--dry-run]
  [--out DIR]`. Before importing deepeval it sets `DEEPEVAL_DISABLE_DOTENV=1` and
  `DEEPEVAL_TELEMETRY_OPT_OUT=1` (DeepEval otherwise loads `.env`; a key leaked that way on Dec 16).
  A `DeepEvalBaseLLM` wrapper around the project's OpenRouter client (`src/mlsec_planner/llm.py`
  patterns, budget guard, timeout, retries) so DeepEval never builds its own OpenAI client.
  `--dry-run`: counts cases, estimates worst-case cost from token counts and prices, no LLM call,
  no network, writes nothing. Refuse run dirs whose records come from a `test*` benchmark unless
  `--allow-test-set` (mirror run_eval.py).
- Output: `deepeval.json` + `deepeval.md` in the run dir: per-run scores and reasons, per-item
  means, overall mean with the same cluster bootstrap as `src/mlsec_planner/benchmark/stats.py`.
- Retrieved text is untrusted: if DeepEval's own prompts cannot spotlight it, say so in the report
  (limitation), do not patch deepeval.
- Tests (`tests/test_deepeval_cases.py`, `tests/test_run_deepeval_script.py`): fake LLM, fixture
  state built in the test (no real run dirs), no network; deepeval-dependent tests use
  `pytest.importorskip("deepeval")`. Assert the env vars are set before the deepeval import.

## Rules
- Edit only the files named above plus `docs/decisions/stream-E.md` (decision log, one line each).
- Do not touch pyproject.toml, uv.lock, config/, contracts.py, app/, agent/, prompts, benchmarks/.
  If a dependency is missing, stop and report.
- Never read, print or source `.env`.
- Run targeted tests while working; run `uv run just test` once at the end (another agent shares
  the machine). Commit on your worktree branch with clear messages.
- Report in at most 15 lines: commits, test counts, which metrics are implemented, dry-run
  output on `runs/eval/20261215-175631` (case count, cost estimate), open questions for Chris.
