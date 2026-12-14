# Saturation rule: offline check (2026-12-14)

Status: analysis only, no code or setting changed (tuning is docs/autonomy.md section 3, not active). Spec: docs/orchestrator/specs/2026-12-14-stream-a-saturation-offline-check.md.

Method: `scripts/check_saturation.py` (read-only, no network, no LLM, no key; checkpoints opened `mode=ro&immutable=1`). For every dev-idea run in runs/bakeoff and runs/e2e of the main checkout (all stored runs, 70 checkpoint files, 49 usable, 21 skipped: 20 bake-off runs and 1 e2e run have no findings or plan), the pool after round r is rebuilt with the real `merge_node` (findings of rounds <= r), the ranking with the real `build_judge_context` (score mode, no reranker). Wall time of the full pass: about 12 s. Same checkpoints give byte-identical output (checked twice).

## Findings

- Today's rule (all new papers >= 3) effectively never triggers: 0 of 49 pivots stopped before max_lit_rounds (3); 1 pivot had a round with fewer than 3 new papers (at the cap). 133 rounds in 49 pivots.
- Round 1 always fills the top 30 by construction (new_top = 30). Of the 80 later rounds (round 2 and 3), 11 add no paper to the top 30 and 23 add at most 2 (column "new in top"); the pool grows to 130 to 170 papers.
- Alternative (new papers inside the top 30 >= t): saves 2 (t=1), 4 (t=2), 6 (t=3, 4) or 8 (t=5) of 133 rounds, i.e. 1.5 to 6 percent. It stops earlier in 11 to 31 pivots but most of those were already at round 3.
- It is not free: with t=1 one pivot loses an expected/neighbour paper from the top 30 (dev-03, arxiv:2512.11949, enters only in round 3: rank 69 after round 2, 5 after round 3); t=2 adds a second (dev-03 glm, arxiv:2506.14261); t>=3 a third (dev-04 glm, arxiv:2411.19876). No threshold gains one.
- Reading: late rounds do surface expected/neighbour papers (the workers exclude known papers, so round 3 pulls new, better-matching ones into a flooded pool), so the saved cost is small and the observed recall loss is real. The score ranking is not comparable across queries (docs: judge_paper_ranking), which also weakens "new in top 30" as a saturation signal.

Recommendation (for Chris, not applied): keep the rule and the parameter as they are, or if rounds must be cut, lower max_lit_rounds rather than change the counting; t=1 is the least harmful alternative (1 loss in 49 pivots, 2 rounds saved). Observation is on bake-off runs of 3 models and 5 dev ideas, so small samples.

Notes: dev-04 and dev-05 have no expected papers (E column n/a). "stop by rule" counts a rule firing in round 3 too (same stop as the cap). Rounds counted are only the observed ones; a counterfactual later round is never simulated.

Settings: saturation_min_new_papers=3, judge_max_papers=30, max_lit_rounds=3, ranking=score (no rerank). Runs analysed: 49; skipped: 21.

Rank columns: expected (E) and neighbour (N) papers, rank in the score ranking of the pool after that round; `*` = inside the top judge_max_papers, `-` = not in the pool.

## dev-01

E = arxiv:2508.21146; N = arxiv:2302.12580, arxiv:2509.05350

| run | pivot | round | pool | new (today) | new in top | E ranks | N ranks |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | 0 | 1 | 79 | 79 | 30 | 1* | 5* 10* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | 0 | 2 | 112 | 33 | 10 | 1* | 6* 12* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | 0 | 3 | 130 | 18 | 0 | 1* | 6* 12* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | 0 | 1 | 92 | 92 | 30 | 5* | 21* 10* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | 0 | 2 | 135 | 43 | 2 | 6* | 22* 11* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | 0 | 3 | 164 | 29 | 0 | 6* | 22* 11* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | 0 | 1 | 108 | 108 | 30 | 2* | - 3* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | 0 | 2 | 125 | 17 | 1 | 2* | 121 3* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | 0 | 3 | 165 | 40 | 5 | 2* | 126 3* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r2-20261210-163330 | 0 | 1 | 54 | 54 | 30 | 10* | - 20* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r2-20261210-163330 | 0 | 2 | 89 | 35 | 6 | 16* | 75 26* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r2-20261210-163330 | 0 | 3 | 123 | 34 | 0 | 16* | 75 26* |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261211-110705 | 0 | 1 | 94 | 94 | 30 | 1* | - 3* |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261211-110705 | 0 | 2 | 123 | 29 | 11 | 1* | 120 5* |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261211-110705 | 0 | 3 | 130 | 7 | 0 | 1* | 120 5* |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261211-110705 | 0 | 1 | 83 | 83 | 30 | 3* | - 5* |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261211-110705 | 0 | 2 | 110 | 27 | 7 | 4* | 105 6* |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261211-110705 | 0 | 3 | 115 | 5 | 4 | 7* | 109 9* |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705 | 0 | 1 | 98 | 98 | 30 | 1* | - 3* |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705 | 0 | 2 | 123 | 25 | 8 | 1* | 118 3* |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705 | 0 | 3 | 138 | 15 | 2 | 1* | 120 3* |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261211-110705 | 0 | 1 | 79 | 79 | 30 | 2* | - 4* |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261211-110705 | 0 | 2 | 117 | 38 | 4 | 2* | 113 4* |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261211-110705 | 0 | 3 | 133 | 16 | 3 | 2* | 116 4* |
| e2e/20261209-114523 | 0 | 1 | 37 | 37 | 30 | 1* | - 7* |
| e2e/20261209-121614 | 0 | 1 | 46 | 46 | 30 | 3* | 5* 1* |
| e2e/20261209-123923 | 0 | 1 | 39 | 39 | 30 | 8* | 12* 2* |
| e2e/20261209-140021 | 0 | 1 | 49 | 49 | 30 | 5* | 4* 10* |
| e2e/20261209-144901 | 0 | 1 | 46 | 46 | 30 | 4* | 6* 10* |
| e2e/20261209-163933 | 0 | 1 | 71 | 71 | 30 | 4* | 19* 7* |
| e2e/20261209-163933 | 0 | 2 | 101 | 30 | 4 | 4* | 23* 8* |
| e2e/20261209-163933 | 0 | 3 | 115 | 14 | 6 | 4* | 29* 8* |

## dev-02

E = arxiv:2606.03002; N = arxiv:2609.30275, arxiv:2507.15977

| run | pivot | round | pool | new (today) | new in top | E ranks | N ranks |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-02-r1-20261210-163330 | 0 | 1 | 121 | 121 | 30 | 119 | - 99 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-02-r1-20261210-163330 | 0 | 2 | 164 | 43 | 13 | 132 | - 112 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-02-r1-20261210-163330 | 0 | 3 | 188 | 24 | 6 | 139 | - 119 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-02-r2-20261210-163330 | 0 | 1 | 93 | 93 | 30 | - | - 66 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-02-r2-20261210-163330 | 0 | 2 | 149 | 56 | 21 | - | - 87 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-02-r2-20261210-163330 | 0 | 3 | 162 | 13 | 2 | - | - 89 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-02-r1-20261210-163330 | 0 | 1 | 96 | 96 | 30 | - | - 86 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-02-r1-20261210-163330 | 0 | 2 | 125 | 29 | 29 | - | - 115 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-02-r1-20261210-163330 | 0 | 3 | 150 | 25 | 0 | - | - 115 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-02-r2-20261210-163330 | 0 | 1 | 60 | 60 | 30 | - | - 46 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-02-r2-20261210-163330 | 0 | 2 | 110 | 50 | 8 | - | - 54 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-02-r2-20261210-163330 | 0 | 3 | 122 | 12 | 2 | - | - 58 |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-02-r1-20261211-110705 | 0 | 1 | 114 | 114 | 30 | 24* | - 88 |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-02-r1-20261211-110705 | 0 | 2 | 149 | 35 | 17 | 41 | - 105 |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-02-r1-20261211-110705 | 0 | 3 | 161 | 12 | 3 | 44 | - 108 |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-02-r2-20261211-110705 | 0 | 1 | 87 | 87 | 30 | 61 | - 75 |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-02-r2-20261211-110705 | 0 | 2 | 126 | 39 | 18 | 79 | - 93 |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-02-r2-20261211-110705 | 0 | 3 | 134 | 8 | 1 | 80 | - 94 |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-02-r1-20261211-110705 | 0 | 1 | 59 | 59 | 30 | 42 | - 38 |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-02-r1-20261211-110705 | 0 | 2 | 100 | 41 | 14 | 56 | - 52 |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-02-r1-20261211-110705 | 0 | 3 | 125 | 25 | 6 | 62 | - 58 |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-02-r2-20261211-110705 | 0 | 1 | 70 | 70 | 30 | - | - 67 |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-02-r2-20261211-110705 | 0 | 2 | 142 | 72 | 6 | 77 | - 73 |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-02-r2-20261211-110705 | 0 | 3 | 169 | 27 | 3 | 80 | - 76 |

## dev-03

E = arxiv:2412.09565; N = arxiv:2505.16004, arxiv:2604.18756, arxiv:2512.11949, arxiv:2506.14261

| run | pivot | round | pool | new (today) | new in top | E ranks | N ranks |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-03-r1-20261210-163330 | 0 | 1 | 83 | 83 | 30 | 9* | - - 76 2* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-03-r1-20261210-163330 | 0 | 2 | 124 | 41 | 17 | 16* | 101 6* 93 3* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-03-r1-20261210-163330 | 0 | 3 | 140 | 16 | 3 | 16* | 104 6* 96 3* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-03-r2-20261210-163330 | 0 | 1 | 73 | 73 | 30 | 3* | - 9* 6* 1* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-03-r2-20261210-163330 | 0 | 2 | 94 | 21 | 12 | 5* | 85 11* 8* 1* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-03-r2-20261210-163330 | 0 | 3 | 104 | 10 | 0 | 5* | 85 11* 8* 1* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-03-r1-20261210-163330 | 0 | 1 | 101 | 101 | 30 | - | - - - 99 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-03-r1-20261210-163330 | 0 | 2 | 151 | 50 | 24 | 12* | 14* 16* 1* 123 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-03-r1-20261210-163330 | 0 | 3 | 170 | 19 | 5 | 17* | 19* 21* 1* 128 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-03-r2-20261210-163330 | 0 | 1 | 58 | 58 | 30 | 2* | 52 4* - - |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-03-r2-20261210-163330 | 0 | 2 | 131 | 73 | 0 | 2* | 52 4* - 69 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-03-r2-20261210-163330 | 0 | 3 | 158 | 27 | 17 | 3* | 69 6* 5* 86 |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-03-r1-20261211-110705 | 0 | 1 | 77 | 77 | 30 | - | - - 66 - |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-03-r1-20261211-110705 | 0 | 2 | 116 | 39 | 14 | 9* | 96 4* 80 - |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-03-r1-20261211-110705 | 0 | 3 | 121 | 5 | 5 | 14* | 101 5* 85 1* |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-03-r2-20261211-110705 | 0 | 1 | 106 | 106 | 30 | 7* | - 6* - - |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-03-r2-20261211-110705 | 0 | 2 | 139 | 33 | 15 | 10* | 125 9* 3* 11* |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-03-r2-20261211-110705 | 0 | 3 | 143 | 4 | 1 | 11* | 126 10* 3* 12* |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-03-r1-20261211-110705 | 0 | 1 | 85 | 85 | 30 | 15* | 18* 4* 8* - |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-03-r1-20261211-110705 | 0 | 2 | 111 | 26 | 1 | 15* | 19* 4* 8* - |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-03-r1-20261211-110705 | 0 | 3 | 129 | 18 | 5 | 18* | 22* 5* 9* 1* |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-03-r2-20261211-110705 | 0 | 1 | 53 | 53 | 30 | 7* | 21* 3* - - |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-03-r2-20261211-110705 | 0 | 2 | 133 | 80 | 5 | 11* | 26* 3* - - |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-03-r2-20261211-110705 | 0 | 3 | 160 | 27 | 8 | 16* | 34 4* - - |
| e2e/20261209-124119 | 0 | 1 | 43 | 43 | 30 | 7* | 9* 6* 1* 8* |
| e2e/20261209-140143 | 0 | 1 | 34 | 34 | 30 | 1* | 2* 3* 8* 9* |
| e2e/20261209-173851 | 0 | 1 | 79 | 79 | 30 | 71 | - - - - |
| e2e/20261209-173851 | 0 | 2 | 112 | 33 | 7 | 78 | - 7* - - |
| e2e/20261209-173851 | 0 | 3 | 162 | 50 | 4 | 82 | 119 11* 5* 152 |

## dev-04

E = ; N = arxiv:2411.19876, arxiv:1906.03006, arxiv:2208.08114, arxiv:2407.01306, arxiv:2611.27543, arxiv:2603.19183, arxiv:2512.13442, doi:10.1007/s10207-026-01289-z

| run | pivot | round | pool | new (today) | new in top | E ranks | N ranks |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-04-r1-20261210-163330 | 0 | 1 | 65 | 65 | 30 | n/a | 4* - 58 - - - - 23* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-04-r1-20261210-163330 | 0 | 2 | 84 | 19 | 6 | n/a | 4* - 64 - - - - 29* |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-04-r1-20261210-163330 | 0 | 3 | 145 | 61 | 5 | n/a | 4* - 69 - - - - 34 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-04-r2-20261210-163330 | 0 | 1 | 76 | 76 | 30 | n/a | 13* - 60 - - - - - |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-04-r2-20261210-163330 | 0 | 2 | 100 | 24 | 7 | n/a | 17* - 67 - - - - 87 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-04-r2-20261210-163330 | 0 | 3 | 106 | 6 | 1 | n/a | 17* - 68 - - - - 88 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-04-r1-20261210-163330 | 0 | 1 | 37 | 37 | 30 | n/a | - - 35 - - - - - |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-04-r1-20261210-163330 | 0 | 2 | 81 | 44 | 15 | n/a | 2* - 50 - - - - - |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-04-r1-20261210-163330 | 0 | 3 | 148 | 67 | 1 | n/a | 2* - 51 - - - - - |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-04-r2-20261210-163330 | 0 | 1 | 101 | 101 | 30 | n/a | - - 89 - - - - - |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-04-r2-20261210-163330 | 0 | 2 | 138 | 37 | 11 | n/a | - - 100 - - - - - |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-04-r2-20261210-163330 | 0 | 3 | 177 | 39 | 8 | n/a | 1* - 108 - - - - 149 |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-04-r1-20261211-110705 | 0 | 1 | 127 | 127 | 30 | n/a | 85 - 113 - - - - - |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-04-r1-20261211-110705 | 0 | 2 | 159 | 32 | 16 | n/a | 101 - 129 - - - - - |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-04-r1-20261211-110705 | 0 | 3 | 174 | 15 | 0 | n/a | 101 - 129 - - - - 161 |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-04-r2-20261211-110705 | 0 | 1 | 93 | 93 | 30 | n/a | 60 - 35 - - - - - |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-04-r2-20261211-110705 | 0 | 2 | 130 | 37 | 16 | n/a | 76 - 51 - - - - 114 |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-04-r2-20261211-110705 | 0 | 3 | 130 | 0 | 0 | n/a | 76 - 51 - - - - 114 |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-04-r1-20261211-110705 | 0 | 1 | 117 | 117 | 30 | n/a | - - 107 - - - - 29* |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-04-r1-20261211-110705 | 0 | 2 | 161 | 44 | 2 | n/a | - - 109 - - - - 31 |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-04-r1-20261211-110705 | 0 | 3 | 170 | 9 | 7 | n/a | 1* - 116 - - - - 38 |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-04-r2-20261211-110705 | 0 | 1 | 61 | 61 | 30 | n/a | - - - - - - - - |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-04-r2-20261211-110705 | 0 | 2 | 103 | 42 | 7 | n/a | 1* - - - - - - 73 |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-04-r2-20261211-110705 | 0 | 3 | 140 | 37 | 9 | n/a | 1* - 133 - - - - 82 |

## dev-05

E = arxiv:2403.06634, arxiv:2403.09539; N = none

| run | pivot | round | pool | new (today) | new in top | E ranks | N ranks |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-05-r1-20261210-163330 | 0 | 1 | 59 | 59 | 30 | 33 - | n/a |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-05-r1-20261210-163330 | 0 | 2 | 132 | 73 | 0 | 33 - | n/a |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-05-r1-20261210-163330 | 0 | 3 | 179 | 47 | 13 | 46 - | n/a |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-05-r2-20261210-163330 | 0 | 1 | 105 | 105 | 30 | 9* - | n/a |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-05-r2-20261210-163330 | 0 | 2 | 152 | 47 | 21 | 30* - | n/a |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-05-r2-20261210-163330 | 0 | 3 | 167 | 15 | 6 | 36 - | n/a |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-05-r1-20261210-163330 | 0 | 1 | 87 | 87 | 30 | 8* - | n/a |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-05-r1-20261210-163330 | 0 | 2 | 129 | 42 | 24 | 42 - | n/a |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-05-r1-20261210-163330 | 0 | 3 | 143 | 14 | 2 | 46 - | n/a |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-05-r2-20261210-163330 | 0 | 1 | 103 | 103 | 30 | 49 - | n/a |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-05-r2-20261210-163330 | 0 | 2 | 158 | 55 | 26 | 75 - | n/a |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-05-r2-20261210-163330 | 0 | 3 | 174 | 16 | 6 | 82 - | n/a |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-05-r1-20261211-110705 | 0 | 1 | 87 | 87 | 30 | 1* 77 | n/a |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-05-r1-20261211-110705 | 0 | 2 | 132 | 45 | 27 | 28* 104 | n/a |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-05-r1-20261211-110705 | 0 | 3 | 149 | 17 | 0 | 28* 104 | n/a |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-05-r2-20261211-110705 | 0 | 1 | 96 | 96 | 30 | 15* - | n/a |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-05-r2-20261211-110705 | 0 | 2 | 156 | 60 | 23 | 38 - | n/a |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-05-r2-20261211-110705 | 0 | 3 | 178 | 22 | 10 | 50 - | n/a |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-05-r1-20261211-110705 | 0 | 1 | 94 | 94 | 30 | 7* 78 | n/a |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-05-r1-20261211-110705 | 0 | 2 | 131 | 37 | 26 | 44 115 | n/a |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-05-r1-20261211-110705 | 0 | 3 | 145 | 14 | 3 | 49 120 | n/a |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-05-r2-20261211-110705 | 0 | 1 | 111 | 111 | 30 | 83 - | n/a |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-05-r2-20261211-110705 | 0 | 2 | 184 | 73 | 15 | 109 - | n/a |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-05-r2-20261211-110705 | 0 | 3 | 198 | 14 | 3 | 114 - | n/a |

## Summary

Pivots analysed: 49; rounds observed: 133; pivots with a round of fewer than 3 new papers: 1; pivots where today's rule stopped before max_lit_rounds (3): 0.

Rounds counted to the stop round of each rule (the observed rounds only; a run that ended before the rule fired counts its last round). Saved = today's rounds minus the alternative's. Lost/gained = pivots where an expected/neighbour paper is in the top 30 at today's stop round but not at the alternative's (lost), or the reverse (gained).

| rule | rounds | saved vs today | pivots stopping by rule | lost | gained |
| --- | --- | --- | --- | --- | --- |
| today (all new >= 3) | 133 | 0 | 1 | 0 | 0 |
| top-30 new >= 1 | 131 | 2 | 11 | 1 | 0 |
| top-30 new >= 2 | 129 | 4 | 17 | 2 | 0 |
| top-30 new >= 3 | 127 | 6 | 22 | 3 | 0 |
| top-30 new >= 4 | 127 | 6 | 28 | 3 | 0 |
| top-30 new >= 5 | 125 | 8 | 31 | 3 | 0 |

Lost/gained detail:

- t=1, 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-03-r2-20261210-163330 pivot 0: lost arxiv:2512.11949 (stop round 2 instead of 3)
- t=2, 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-03-r2-20261210-163330 pivot 0: lost arxiv:2512.11949 (stop round 2 instead of 3)
- t=2, 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-03-r1-20261211-110705 pivot 0: lost arxiv:2506.14261 (stop round 2 instead of 3)
- t=3, 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-03-r2-20261210-163330 pivot 0: lost arxiv:2512.11949 (stop round 2 instead of 3)
- t=3, 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-03-r1-20261211-110705 pivot 0: lost arxiv:2506.14261 (stop round 2 instead of 3)
- t=3, 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-04-r1-20261211-110705 pivot 0: lost arxiv:2411.19876 (stop round 2 instead of 3)
- t=4, 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-03-r2-20261210-163330 pivot 0: lost arxiv:2512.11949 (stop round 2 instead of 3)
- t=4, 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-03-r1-20261211-110705 pivot 0: lost arxiv:2506.14261 (stop round 2 instead of 3)
- t=4, 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-04-r1-20261211-110705 pivot 0: lost arxiv:2411.19876 (stop round 2 instead of 3)
- t=5, 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-03-r2-20261210-163330 pivot 0: lost arxiv:2512.11949 (stop round 2 instead of 3)
- t=5, 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-03-r1-20261211-110705 pivot 0: lost arxiv:2506.14261 (stop round 2 instead of 3)
- t=5, 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-04-r1-20261211-110705 pivot 0: lost arxiv:2411.19876 (stop round 2 instead of 3)

## Skipped

- 20261210-163330/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-openai_gpt-5.4-nano-20260317-dev-02-r1-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-openai_gpt-5.4-nano-20260317-dev-02-r2-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-openai_gpt-5.4-nano-20260317-dev-03-r1-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-openai_gpt-5.4-nano-20260317-dev-03-r2-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-openai_gpt-5.4-nano-20260317-dev-04-r1-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-openai_gpt-5.4-nano-20260317-dev-04-r2-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-openai_gpt-5.4-nano-20260317-dev-05-r1-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-openai_gpt-5.4-nano-20260317-dev-05-r2-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-z-ai_glm-5.2-20260616-dev-02-r1-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-z-ai_glm-5.2-20260616-dev-02-r2-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-z-ai_glm-5.2-20260616-dev-03-r1-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-z-ai_glm-5.2-20260616-dev-03-r2-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-z-ai_glm-5.2-20260616-dev-04-r1-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-z-ai_glm-5.2-20260616-dev-04-r2-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-z-ai_glm-5.2-20260616-dev-05-r1-20261210-163330: no findings or plan
- 20261210-163330/bakeoff-z-ai_glm-5.2-20260616-dev-05-r2-20261210-163330: no findings or plan
- e2e/20261209-110344: no findings or plan
