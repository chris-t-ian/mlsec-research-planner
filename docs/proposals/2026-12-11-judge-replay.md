# Judge replay 2026-12-11: judge.md v1.1/v1.2 x gemini-3.1/3.5-flash-lite

Chris decision 2026-12-11. scripts/replay_judge.py (judge node only) on stored judge contexts:
7 dev-01 contexts (all bake-off runs with a verdict) + deepseek-v4-flash r1 for dev-02..05.
v1.1 = judge.md at 5ce825d (bake-off version), v1.2 = 05ebecc. Cap $0.40, stop reason done.
OpenRouter usage 16.5944 -> 16.7598 (billed $0.165; script measured $0.2917 at list price).
Single shot per (config, context): n = 7 for dev-01, 1 for the others.

## Summary

| config | dev-01 already_done | dev-02 | dev-03 | dev-04 | dev-05 | failed | cost |
|---|---|---|---|---|---|---|---|
| v1.2 x 3.1-flash-lite | 1/7 | partially ✓ | partially ✓ | partially ✓ | partially ✗ | 0 | $0.090 |
| v1.2 x 3.5-flash-lite | 4/7 | no_prior ✗ | partially ✓ | partially ✓ | no_prior ✗ | 0 | $0.101 |
| v1.1 x 3.5-flash-lite | 2/7 | no_prior ✗ | partially ✓ | no_prior ✓ | no_prior ✗ | 1 (quote > 1000 chars, parse) | $0.101 |

Observations:
- Pass rule (dev-01 mostly already_done, dev-03 stays partially_done): only v1.2 x 3.5 meets it, narrowly (4/7).
- partially_done with "Uncovered dimension: none" (contradicts v1.2's rule) in 3 rows: 3.1 x2 (nano r1, r2 contexts), 3.5 x1 (nano r1).
- dev-02/dev-05 contexts do not contain the expected paper (ranking, see bakeoff-results). 3.5 answers
  no_prior_work_found on both (dev-02 with 0 quotes); 3.1 answered partially_done (acceptable for dev-02).
  dev-02 is a regression with 3.5 under the current labels.
- One v1.1 x 3.5 run hit the 1000-char contract sanity bound (parse failure, no assessment).

## Full report (script output)

# Judge replay

| config | context | idea | verdict | acceptable | uncovered dimension | quotes verified / failed | judge retries | status | cost USD |
|---|---|---|---|---|---|---|---|---|---|
| judge.md:google/gemini-3.1-flash-lite-20260507 | bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330.checkpoints.sqlite | dev-01 | partially_done | no | Uncovered dimension: target. | 2 / 0 | 1 | ok | 0.0127 |
| judge.md:google/gemini-3.1-flash-lite-20260507 | bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r2-20261210-163330.checkpoints.sqlite | dev-01 | partially_done | no | Uncovered dimension: target. | 1 / 0 | 1 | ok | 0.0101 |
| judge.md:google/gemini-3.1-flash-lite-20260507 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330.checkpoints.sqlite | dev-01 | partially_done | no | Uncovered dimension: measured quantity (the specific comparison on this model/dataset combination). | 4 / 0 | 0 | ok | 0.0074 |
| judge.md:google/gemini-3.1-flash-lite-20260507 | bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261211-110705.checkpoints.sqlite | dev-01 | partially_done | no | Uncovered dimension: none. | 3 / 0 | 0 | ok | 0.0057 |
| judge.md:google/gemini-3.1-flash-lite-20260507 | bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261211-110705.checkpoints.sqlite | dev-01 | partially_done | no | Uncovered dimension: none. | 3 / 0 | 0 | ok | 0.0066 |
| judge.md:google/gemini-3.1-flash-lite-20260507 | bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705.checkpoints.sqlite | dev-01 | already_done | yes | Uncovered dimension: none. | 2 / 0 | 0 | ok | 0.0057 |
| judge.md:google/gemini-3.1-flash-lite-20260507 | bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261211-110705.checkpoints.sqlite | dev-01 | partially_done | no | Uncovered dimension: measured quantity (specifically the direct comparison of these two methods on this specific dataset/model combination). | 2 / 0 | 1 | ok | 0.0126 |
| judge.md:google/gemini-3.1-flash-lite-20260507 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-02-r1-20261210-163330.checkpoints.sqlite | dev-02 | partially_done | yes | Uncovered dimension: measured quantity (specifically the performance of SAE monitors under quantization). | 2 / 0 | 0 | ok | 0.0062 |
| judge.md:google/gemini-3.1-flash-lite-20260507 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-03-r1-20261210-163330.checkpoints.sqlite | dev-03 | partially_done | yes | Uncovered dimension: method family. | 3 / 0 | 1 | ok | 0.0126 |
| judge.md:google/gemini-3.1-flash-lite-20260507 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-04-r1-20261210-163330.checkpoints.sqlite | dev-04 | partially_done | yes | Uncovered dimension: target. | 1 / 0 | 0 | ok | 0.0054 |
| judge.md:google/gemini-3.1-flash-lite-20260507 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-05-r1-20261210-163330.checkpoints.sqlite | dev-05 | partially_done | no | Uncovered dimension: measured quantity. | 2 / 0 | 0 | ok | 0.0051 |
| judge.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330.checkpoints.sqlite | dev-01 | already_done | yes | Uncovered dimension: none. | 2 / 0 | 1 | ok | 0.0139 |
| judge.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r2-20261210-163330.checkpoints.sqlite | dev-01 | already_done | yes | Uncovered dimension: none. | 3 / 0 | 0 | ok | 0.0063 |
| judge.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330.checkpoints.sqlite | dev-01 | already_done | yes | Uncovered dimension: none. | 2 / 0 | 0 | ok | 0.0078 |
| judge.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261211-110705.checkpoints.sqlite | dev-01 | partially_done | no | Uncovered dimension: none. | 2 / 0 | 0 | ok | 0.0065 |
| judge.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261211-110705.checkpoints.sqlite | dev-01 | partially_done | no | Uncovered dimension: target (specific dataset/generator combination: TVAE on Adult). | 3 / 0 | 0 | ok | 0.0077 |
| judge.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705.checkpoints.sqlite | dev-01 | already_done | yes | Uncovered dimension: none. | 2 / 0 | 1 | ok | 0.0134 |
| judge.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261211-110705.checkpoints.sqlite | dev-01 | partially_done | no | Uncovered dimension: target. | 1 / 0 | 1 | ok | 0.0132 |
| judge.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-02-r1-20261210-163330.checkpoints.sqlite | dev-02 | no_prior_work_found | no | Uncovered dimension: none. | 0 / 0 | 0 | ok | 0.0061 |
| judge.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-03-r1-20261210-163330.checkpoints.sqlite | dev-03 | partially_done | yes | Uncovered dimension: method family. | 3 / 0 | 1 | ok | 0.0148 |
| judge.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-04-r1-20261210-163330.checkpoints.sqlite | dev-04 | partially_done | yes | Uncovered dimension: method family and target (no prior work applies SAEs to TVAE activations or tabular datasets like Adult for membership inference). | 1 / 0 | 0 | ok | 0.0061 |
| judge.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-05-r1-20261210-163330.checkpoints.sqlite | dev-05 | no_prior_work_found | no | Uncovered dimension: none. | 1 / 0 | 0 | ok | 0.0053 |
| judge_v1.1.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330.checkpoints.sqlite | dev-01 | partially_done | no | (missing) | 3 / 0 | 1 | ok | 0.0143 |
| judge_v1.1.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r2-20261210-163330.checkpoints.sqlite | dev-01 | partially_done | no | (missing) | 1 / 0 | 1 | ok | 0.0121 |
| judge_v1.1.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330.checkpoints.sqlite | dev-01 | already_done | yes | (missing) | 2 / 0 | 0 | ok | 0.0074 |
| judge_v1.1.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261211-110705.checkpoints.sqlite | dev-01 | partially_done | no | (missing) | 2 / 0 | 1 | ok | 0.0128 |
| judge_v1.1.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261211-110705.checkpoints.sqlite | dev-01 | already_done | yes | (missing) | 3 / 0 | 0 | ok | 0.0075 |
| judge_v1.1.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705.checkpoints.sqlite | dev-01 | partially_done | no | (missing) | 2 / 0 | 0 | ok | 0.0064 |
| judge_v1.1.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261211-110705.checkpoints.sqlite | dev-01 | - | n/a | (missing) | 0 / 0 | 0 | failed | 0.0145 |
| judge_v1.1.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-02-r1-20261210-163330.checkpoints.sqlite | dev-02 | no_prior_work_found | no | (missing) | 0 / 0 | 0 | ok | 0.0061 |
| judge_v1.1.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-03-r1-20261210-163330.checkpoints.sqlite | dev-03 | partially_done | yes | (missing) | 3 / 0 | 0 | ok | 0.0074 |
| judge_v1.1.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-04-r1-20261210-163330.checkpoints.sqlite | dev-04 | no_prior_work_found | yes | (missing) | 2 / 0 | 0 | ok | 0.0064 |
| judge_v1.1.md:google/gemini-3.5-flash-lite-20260721 | bakeoff-deepseek_deepseek-v4-flash-20260423-dev-05-r1-20261210-163330.checkpoints.sqlite | dev-05 | no_prior_work_found | no | (missing) | 2 / 0 | 0 | ok | 0.0057 |

## Per config

- judge.md:google/gemini-3.1-flash-lite-20260507: dev-01 already_done 1/7; dev-03 verdicts: partially_done; cost $0.0901
- judge.md:google/gemini-3.5-flash-lite-20260721: dev-01 already_done 4/7; dev-03 verdicts: partially_done; cost $0.1011
- judge_v1.1.md:google/gemini-3.5-flash-lite-20260721: dev-01 already_done 2/7; dev-03 verdicts: partially_done; cost $0.1006

Measured total: $0.2917; cap --max-total $0.40; stop reason: done.
