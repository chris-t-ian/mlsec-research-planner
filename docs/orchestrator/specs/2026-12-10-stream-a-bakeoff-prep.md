# Spec 2026-12-10 stream-a: bake-off script prep for Chris's bake-off GO

Chris 2026-12-10 (verbatim): "Bake-off GO after ranking decision + judge_retry.md. Candidates:
deepseek/deepseek-v4.1-flash-20260910 (control), deepseek/deepseek-v4-flash-20260423,
openai/gpt-5.4-nano-20260317 (reasoning_effort low), z-ai/glm-5.2-20260616. Prices: Chris adds to
models.prices (list price, dated). 2 repeats per model x idea, sources local_kb,arxiv,openalex,
--budget 0.15 per run, cumulative cap $1.50. Primary metrics: schema validity, tool-call errors,
expected paper retrieved (literature, not judge context), cost; verdict vs label secondary."

Gaps in scripts/run_bakeoff.py (main 3a15b67): no repeats; no per-model request params; the
"expected found" metric is judge-citation based, not literature retrieval.

## Goal
1. `--repeats N` (default 1): each (model, idea) runs N times; run JSON names carry the repeat
   index; the cumulative cap check stays before every run (micro-USD).
2. `--model-param <model_id>:<key>=<value>` (repeatable), applied in memory to that candidate's
   worker client only; support `reasoning_effort=low` (OpenRouter `reasoning: {"effort": "low"}`
   via the ChatOpenAI client; verify the kwarg path with a fake transport, no real call).
   Unknown keys -> friendly error before any run. Never written to settings.yaml.
3. Metrics, summary.md column order = Chris's priority:
   primary: schema validity (schema failures / worker calls), tool-call errors, expected paper
   retrieved = any expected_id (normalize_paper_id) in the merged literature papers (not the judge
   context), cost (mean, max, total); secondary: verdict accuracy, judge-citation score (current).
   Per model aggregates over repeats (mean + min/max where meaningful). Items without expected_ids
   are excluded from "expected retrieved" (n shown).
4. Dry-run mode `--dry-run`: validates models, prices (all candidates in models.prices),
   critic-provider clash pre-check, model params, sources, and prints the planned run count and
   worst-case cost (runs x budget) without any LLM/network call.

Acceptance: `uv run just test` green, offline; tests for repeats + cap, model params on fake
transport, retrieval metric (expected in literature but not in judge context counts), dry-run
makes no calls. No paid calls. Do not touch contracts.py, prompts, settings.yaml, config.py,
sources, experiments, benchmarks. One or two commits, D-number, report <= 10 lines.

## Run (orchestrator, only after: Chris's ranking decision + judge_retry.md final + prices on main)
uv run python scripts/run_bakeoff.py --models deepseek/deepseek-v4.1-flash-20260910,deepseek/deepseek-v4-flash-20260423,openai/gpt-5.4-nano-20260317,z-ai/glm-5.2-20260616 \
  --model-param openai/gpt-5.4-nano-20260317:reasoning_effort=low --repeats 2 \
  --sources local_kb,arxiv,openalex --budget-per-run 0.15 --max-total 1.50
(--dry-run first; usage check before/after with scripts/openrouter_usage.py.)
