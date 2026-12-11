# Bake-off 2026-12-10: results and budget-guard finding

Run: runs/bakeoff/20261210-163330 (gitignored), spec command from 2026-12-10-stream-a-bakeoff-prep.md.
OpenRouter usage: before 15.3539, after 15.7164, actual spend $0.3625 (script measured $0.3801 at list price).

## Summary (copied from summary.md)

| model | runs | schema failures / tool calls | tool errors (total, min-max) | expected retrieved (literature) | mean cost / max / total (USD) | verdict accuracy | judge-citation score |
|---|---|---|---|---|---|---|---|
| deepseek/deepseek-v4.1-flash-20260910 | 10 | 0/722 = 0.0% | 64 (0-21) | 6/8 | 0.0214 / 0.0310 / 0.2137 | 6/10 | 4/10 |
| deepseek/deepseek-v4-flash-20260423 | 10 | 0/723 = 0.0% | 52 (0-13) | 7/8 | 0.0151 / 0.0222 / 0.1513 | 6/10 | 3/10 |
| openai/gpt-5.4-nano-20260317 | 10 | 0/0 | 0 (0-0) | 0/8 | 0.0007 / 0.0009 / 0.0072 | 0/10 | 0/10 |
| z-ai/glm-5.2-20260616 | 10 | 0/0 | 0 (0-0) | 0/8 | 0.0008 / 0.0010 / 0.0078 | 0/10 | 0/10 |

Expected retrieved counts runs where an expected paper is in the merged literature (items without expected ids are left out; n is shown). Score = verdict acceptable and an expected paper cited with a verified quote.
Measured total cost: $0.3801 of --max-total $1.50.
Costs are list price (no prompt-cache discount for anthropic/* models).
Complete rounds: 2 of 2; idea blocks run: 10 of 10 (0 in the last partial round). Stop reason: done.
Completed (idea, repeat) sets are equal for every model: yes.

## Finding: gpt-5.4-nano and glm-5.2 never reached the literature phase

All 20 of their runs: planner OK, then budget_literature refused the phase (status budget_exhausted,
0 tool calls). Not a model failure: the phase estimate (nodes.py phase_estimate_usd) is
3 workers x worker_max_tool_calls (6) x (prompt + llm.max_tokens 8192 at output price).
Approximate literature worst case per run (prompt ~2.5k tokens):

| model | max_tokens 8192 | 4096 | 2048 |
|---|---|---|---|
| glm-5.2 (out $5.8/1M) | 0.856 | 0.428 | 0.214 |
| gpt-5.4-nano (out $1.25/1M) | 0.193 | 0.101 | 0.055 |
| deepseek-v4.1-flash | 0.076 | 0.041 | 0.023 |
| deepseek-v4-flash | 0.031 | 0.017 | 0.011 |

With --budget-per-run 0.15 only the two deepseek models fit. Their "0/8 expected retrieved,
0/10 verdict" rows are therefore not comparable and must not be read as results.
Observed real output per call is far below the cap (deepseek workers ~300 tokens/call, judge ~830).

Also seen: one judge call (google/gemini-3.1-flash-lite) failed parsing: a quote >500 chars
(NoveltyOut bound); arXiv relaxed query rate_limited 8 times (strict empty result returned).

## Rerun 2026-12-11: gpt-5.4-nano and glm-5.2 (option A)

Run: runs/bakeoff/20261211-110705, --budget-per-run 0.90 --max-total 2.50 (planner.run_budget_usd 0.90),
otherwise the same command. 2/2 rounds, 10/10 blocks, stop reason done; equal (idea, repeat) sets: yes.
OpenRouter usage: before 15.7177, after 16.2077, actual spend $0.4900 (script measured $0.6984 at list price).
Wall time 42 min (nano 18.4, glm 23.1).

## Combined (DeepSeek from 20261210-163330, nano/glm from 20261211-110705; 10 runs each)

| model | schema failures / tool calls | tool errors | expected retrieved | mean / max cost (USD) | verdict | citation score |
|---|---|---|---|---|---|---|
| deepseek-v4.1-flash (control) | 0/722 | 64 | 6/8 | 0.0214 / 0.0310 | 6/10 | 4/10 |
| deepseek-v4-flash | 0/723 | 52 | 7/8 | 0.0151 / 0.0222 | 6/10 | 3/10 |
| gpt-5.4-nano (reasoning low) | 0/701 | 5 | 8/8 | 0.0266 / 0.0314 | 7/10 | 4/10 |
| glm-5.2 | 0/752 | 38 | 8/8 | 0.0433 / 0.0471 | 5/10 | 2/10 |

Caveats:
- Every tool error in all four rows is kind rate_limited (arXiv HTTP 429), i.e. depends on arXiv load at
  run time, not on the model. The two runs were on different days; tool errors are not a clean model metric.
- n = 10 per model (8 with expected ids); differences of 1-2 runs are within noise.
- One judge parse failure again (quote > 500 chars, google/gemini-3.1-flash-lite).
- glm input price 0.007/1M in settings.yaml still to be verified by Chris.
