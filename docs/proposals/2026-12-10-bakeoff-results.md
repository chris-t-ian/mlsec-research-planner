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

## Per-run detail (all 40 valid runs)

Source: final checkpoint state of each run (judge_context = exactly what the judge saw; 30 papers in
every run) plus the per-run JSON. "expected: where": ctx #k = in judge context at rank k;
lit only = retrieved but outside the top 30; — = not retrieved. score = verdict acceptable AND an
expected id cited with a verified quote (dev-04 has no expected ids: verdict only).
Max score: 1 per run, 2 per idea per model, 10 per model.

| idea | r | model | verdict | ok | expected: where | ctx papers | cited (closest_work) | quotes ok/failed | neighbors in ctx | score | cost $ |
|---|---|---|---|---|---|---|---|---|---|---|---|
| dev-01 | 1 | deepseek-v4-flash | partially_done | ✗ | 2508.21146 ctx #1 | 30 | 2508.21146, 2509.05350, 2505.01524 | 4/0 | 2302.12580, 2509.05350 | 0 | 0.014 |
| dev-01 | 2 | deepseek-v4-flash | None | ✗ | 2508.21146 ctx #6 | 30 | — | 0/0 | 2302.12580, 2509.05350 | 0 | 0.022 |
| dev-01 | 1 | deepseek-v4.1-flash | partially_done | ✗ | 2508.21146 ctx #2 | 30 | 2508.21146, 2406.13012 | 2/1 | 2509.05350 | 0 | 0.031 |
| dev-01 | 2 | deepseek-v4.1-flash | partially_done | ✗ | 2508.21146 ctx #16 | 30 | 2508.21146, 2512.08875 | 2/0 | 2509.05350 | 0 | 0.031 |
| dev-01 | 1 | glm-5.2 | partially_done | ✗ | 2508.21146 ctx #1 | 30 | 2508.21146, 2602.07126 | 3/0 | 2509.05350 | 0 | 0.045 |
| dev-01 | 2 | glm-5.2 | partially_done | ✗ | 2508.21146 ctx #2 | 30 | 2508.21146, 2509.05350 | 2/0 | 2509.05350 | 0 | 0.044 |
| dev-01 | 1 | gpt-5.4-nano | partially_done | ✗ | 2508.21146 ctx #1 | 30 | 2508.21146, 2509.05350, 2505.01524 | 3/0 | 2509.05350 | 0 | 0.031 |
| dev-01 | 2 | gpt-5.4-nano | partially_done | ✗ | 2508.21146 ctx #7 | 30 | 2508.21146, 2509.18014 | 4/0 | 2509.05350 | 0 | 0.024 |
| dev-02 | 1 | deepseek-v4-flash | partially_done | ✓ | 2606.03002 lit only | 30 | 2602.12418, 2505.16004 | 2/0 | — | 0 | 0.013 |
| dev-02 | 2 | deepseek-v4-flash | partially_done | ✓ | 2606.03002 — | 30 | 2603.02219 | 1/0 | — | 0 | 0.013 |
| dev-02 | 1 | deepseek-v4.1-flash | partially_done | ✓ | 2606.03002 — | 30 | 2602.11388, 2509.22067 | 2/0 | — | 0 | 0.017 |
| dev-02 | 2 | deepseek-v4.1-flash | partially_done | ✓ | 2606.03002 — | 30 | 2412.09565, 2602.12418 | 2/0 | — | 0 | 0.014 |
| dev-02 | 1 | glm-5.2 | partially_done | ✓ | 2606.03002 lit only | 30 | 2602.11388 | 1/0 | — | 0 | 0.045 |
| dev-02 | 2 | glm-5.2 | partially_done | ✓ | 2606.03002 lit only | 30 | 2603.04069, 2506.14261, 2507.07700 | 3/0 | — | 0 | 0.047 |
| dev-02 | 1 | gpt-5.4-nano | partially_done | ✓ | 2606.03002 lit only | 30 | 2603.02219 | 1/0 | — | 0 | 0.025 |
| dev-02 | 2 | gpt-5.4-nano | partially_done | ✓ | 2606.03002 lit only | 30 | 2603.02219, 2412.09565 | 2/0 | — | 0 | 0.029 |
| dev-03 | 1 | deepseek-v4-flash | partially_done | ✓ | 2412.09565 ctx #16 | 30 | 2412.09565, 2604.18756, 2509.22067 | 3/0 | 2604.18756, 2506.14261 | 1 | 0.013 |
| dev-03 | 2 | deepseek-v4-flash | partially_done | ✓ | 2412.09565 ctx #5 | 30 | 2506.14261, 2406.11717, 2402.08679 | 3/0 | 2604.18756, 2512.11949, 2506.14261 | 0 | 0.021 |
| dev-03 | 1 | deepseek-v4.1-flash | partially_done | ✓ | 2412.09565 ctx #17 | 30 | 2402.08679, 2412.09565, 2604.18756 | 3/0 | 2505.16004, 2604.18756, 2512.11949 | 1 | 0.024 |
| dev-03 | 2 | deepseek-v4.1-flash | partially_done | ✓ | 2412.09565 ctx #3 | 30 | 2604.18756, 2512.11949, 2412.09565 | 3/0 | 2604.18756, 2512.11949 | 1 | 0.016 |
| dev-03 | 1 | glm-5.2 | partially_done | ✓ | 2412.09565 ctx #18 | 30 | 2406.11717, 2604.18756 | 2/0 | 2505.16004, 2604.18756, 2512.11949, 2506.14261 | 0 | 0.041 |
| dev-03 | 2 | glm-5.2 | None | ✗ | 2412.09565 ctx #16 | 30 | — | 0/0 | 2604.18756 | 0 | 0.047 |
| dev-03 | 1 | gpt-5.4-nano | partially_done | ✓ | 2412.09565 ctx #14 | 30 | 2412.09565, 2604.18756 | 3/0 | 2604.18756, 2506.14261 | 1 | 0.023 |
| dev-03 | 2 | gpt-5.4-nano | partially_done | ✓ | 2412.09565 ctx #11 | 30 | 2606.18322, 2607.08883, 2604.18756 | 3/0 | 2604.18756, 2512.11949, 2506.14261 | 0 | 0.031 |
| dev-04 | 1 | deepseek-v4-flash | partially_done | ✓ | (none) | 30 | 2411.19876, 2601.12937, W7239572876 | 3/0 | 2411.19876 | 1 | 0.018 |
| dev-04 | 2 | deepseek-v4-flash | partially_done | ✓ | (none) | 30 | 2606.18322, 2411.19876, 2509.05350 | 3/0 | 2411.19876 | 1 | 0.012 |
| dev-04 | 1 | deepseek-v4.1-flash | partially_done | ✓ | (none) | 30 | 2302.12580, 2412.09565 | 2/0 | 2411.19876 | 1 | 0.027 |
| dev-04 | 2 | deepseek-v4.1-flash | partially_done | ✓ | (none) | 30 | 2603.19185, 2502.16681, 2411.19876 | 3/0 | 2411.19876 | 1 | 0.016 |
| dev-04 | 1 | glm-5.2 | partially_done | ✓ | (none) | 30 | 2502.03407, 2411.19876, 2512.08875 | 3/0 | 2411.19876 | 1 | 0.037 |
| dev-04 | 2 | glm-5.2 | partially_done | ✓ | (none) | 30 | 2603.19185, 2411.19876, 2410.14670 | 3/0 | 2411.19876 | 1 | 0.043 |
| dev-04 | 1 | gpt-5.4-nano | partially_done | ✓ | (none) | 30 | 2601.12937, 2508.21146, 2502.16681 | 3/0 | — | 1 | 0.026 |
| dev-04 | 2 | gpt-5.4-nano | partially_done | ✓ | (none) | 30 | 2606.18322, 2512.08875, 2404.14082 | 3/0 | — | 1 | 0.028 |
| dev-05 | 1 | deepseek-v4-flash | partially_done | ✗ | 2403.06634 lit only; 2403.09539 — | 30 | 2206.07758, 2605.29979 | 2/0 | — | 0 | 0.012 |
| dev-05 | 2 | deepseek-v4-flash | partially_done | ✗ | 2403.06634 lit only; 2403.09539 — | 30 | 2012.07805, 2310.06816 | 2/0 | — | 0 | 0.013 |
| dev-05 | 1 | deepseek-v4.1-flash | partially_done | ✗ | 2403.06634 lit only; 2403.09539 — | 30 | 2310.06816, 2402.04013 | 2/0 | — | 0 | 0.015 |
| dev-05 | 2 | deepseek-v4.1-flash | partially_done | ✗ | 2403.06634 lit only; 2403.09539 — | 30 | 2305.03010, 2409.18025 | 2/0 | — | 0 | 0.022 |
| dev-05 | 1 | glm-5.2 | no_prior_work_found | ✗ | 2403.06634 lit only; 2403.09539 lit only | 30 | 2310.06816, 1906.02108 | 2/0 | — | 0 | 0.042 |
| dev-05 | 2 | glm-5.2 | partially_done | ✗ | 2403.06634 lit only; 2403.09539 — | 30 | 2206.07758, 1902.08874 | 2/0 | — | 0 | 0.042 |
| dev-05 | 1 | gpt-5.4-nano | already_done | ✓ | 2403.06634 ctx #28; 2403.09539 lit only | 30 | 2403.06634, 2607.01313 | 2/0 | — | 1 | 0.024 |
| dev-05 | 2 | gpt-5.4-nano | partially_done | ✗ | 2403.06634 lit only; 2403.09539 — | 30 | 2206.07758 | 1/0 | — | 0 | 0.025 |

Observations:
- dev-01: expected 2508.21146 in context in 8/8 runs (rank 1-16) and cited with verified quotes in 7/8;
  verdict partially_done every time (1 run failed). Judge calibration (already_done vs partially_done).
- dev-02: expected 2606.03002 never in the judge context (retrieved in 5/8, then ranked out).
- dev-05: 2403.06634 retrieved in 8/8, in context once (nano r1, rank 28) = the only dev-05 point.
- dev-04: nano had no neighbor in context in either run; under the label comment "partial only if
  citing a neighbor" (not enforced by the script) its 2 points would not count.
- glm dev-05 r1: verdict no_prior_work_found with 2 papers in closest_work (contradiction).

## dev-02 offline replay (score vs rerank, judge_max_papers 30)

scripts/replay_judge_context.py on the checkpoint states (no LLM, no network). Rank among all ranked papers.

| run | papers | 2606.03002 (expected) score / rerank | 2507.15977 (neighbor) score / rerank | rerank scorer time |
|---|---|---|---|---|
| deepseek-v4-flash r1 | 186 | 139 / **10** | 119 / **25** | 626 s |
| deepseek-v4-flash r2 | 159 | not retrieved | 89 / **20** | 602 s |
| deepseek-v4.1-flash r1 | 150 | not retrieved | 115 / **5** | 621 s |
| deepseek-v4.1-flash r2 | 120 | not retrieved | 58 / **4** | 381 s |
| gpt-5.4-nano r1 | 158 | 44 / **16** | 108 / **5** | 516 s |
| gpt-5.4-nano r2 | 134 | 80 / **18** | 94 / 48 | 707 s |
| glm-5.2 r1 | 125 | 62 / **10** | 58 / 35 | 441 s |
| glm-5.2 r2 | 168 | 80 / **7** | 76 / **11** | 537 s |

(neighbor 2609.30275 not retrieved in any run.) Bold = inside top 30.
With rerank the expected paper enters the judge context in 5/5 runs where it was retrieved (score: 0/5);
the neighbor in 6/8 (score: 0/8). Cost: 6-12 min CPU per run on this Mac (score mode: 0-53 s,
it scores only 0-18 passages). Whether the judge would then cite it needs a paid run.

## dev-01: is the label reachable?

In all 8 dev-01 runs the judge's stated difference for 2508.21146 is "does not report TVAE on Adult".
Check of the stored passages: in no run does any retrieved passage of 2508.21146 (1-8 per run,
1-3 in the judge context) contain "Adult" at all. The label (Adult in the paper's benchmark, checked by
Chris) needs evidence the pipeline never retrieved, so partially_done is what the passages support.

## CORRECTION 2026-12-16: this bake-off did not compare worker models

A bug in `agent/planner/llm_client.py` `tool_client` (from ef555ad, Dec 9) used the candidate
model only as a label and for the price; the worker runnable was always built on `models.main`
(then `deepseek/deepseek-v4.1-flash-20260910`), with the candidate as fallback only. Found by
the reviewer on Dec 16; fixed in spec 2026-12-16-stream-a-bakeoff-worker-model.md.

Consequences:
- All four "candidates" in both rounds ran the same worker model. Differences between rows are
  run-to-run noise. Costs and "budget_exhausted" for gpt-5.4-nano and glm-5.2 are
  deepseek token counts priced at the candidates' list prices.
- The Dec 11 choice of main = deepseek-v4-flash-20260423 is not supported by this table. Chris
  kept it (2026-12-16, option a); its evidence is the dev eval on the real model
  (runs/eval/20261215-175631: verdict 86.7 %, citation 75 %, design 100 %, $0.02/run).
- Still valid: the judge-failure analysis, the ranking/rerank and dev-01 retrieval analyses (they
  do not depend on which model wrote the queries; all samples come from v4.1-flash workers),
  and the judge replays (judge model swapped via a settings copy, unaffected). The judge replay
  contexts labelled "v4-flash r1" were produced by v4.1-flash workers.
