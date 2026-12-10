# Judge paper ranking replay: score vs rerank

Scorer: cross-encoder. No LLM call, no network. Rank = position among all retrieved papers that have a passage (1 = best); the judge sees the top judge_max_papers.

## 20261209-110344.json (dev-01)

Skipped: no literature in the run (failed before merge).

## 20261209-163933.json (dev-01)

| role | id | score mode | rerank mode |
| --- | --- | --- | --- |
| expected | arxiv:2508.21146 | 4 | 2 |
| neighbor | arxiv:2302.12580 | 29 (retrieved, outside top 25) | 24 |
| neighbor | arxiv:2509.05350 | 8 | 1 |

- Top 25 of 113 ranked papers; entering with rerank: arxiv:2208.08114, arxiv:2402.10686, arxiv:2611.18909, arxiv:2406.13012, arxiv:2603.10937, doi:10.1109/icaisf70757.2026.11767339, arxiv:2612.02259, arxiv:2411.01357, arxiv:2510.16037, arxiv:2605.14686, doi:10.3390/app162311839, arxiv:2505.01524, arxiv:2302.12580, arxiv:2605.11527; leaving: arxiv:2404.17399, arxiv:2403.01218, arxiv:2302.01316, arxiv:2211.06550, arxiv:2103.07853, arxiv:2306.10308, arxiv:2310.09266, arxiv:2110.08324, arxiv:1705.07663, arxiv:2410.07582, arxiv:2512.08875, arxiv:2006.07709, arxiv:1802.04889, arxiv:2411.19876.
- Scorer wall time: score mode 58.3 s (14 passages), rerank mode 517.6 s (135 passages).

## 20261209-173851.json (dev-03)

| role | id | score mode | rerank mode |
| --- | --- | --- | --- |
| expected | arxiv:2412.09565 | 82 (retrieved, outside top 25) | 56 (retrieved, outside top 25) |
| neighbor | arxiv:2505.16004 | 119 (retrieved, outside top 25) | 1 |
| neighbor | arxiv:2604.18756 | 11 | 8 |
| neighbor | arxiv:2512.11949 | 5 | 46 (retrieved, outside top 25) |
| neighbor | arxiv:2506.14261 | 152 (retrieved, outside top 25) | 38 (retrieved, outside top 25) |

- Top 25 of 158 ranked papers; entering with rerank: arxiv:2505.16004, arxiv:2508.10404, doi:10.1145/3841580.3841623, arxiv:2512.06655, doi:10.18653/v1/2025.acl-long.1139, arxiv:2505.20322, arxiv:2505.24428, arxiv:2609.16229, arxiv:2502.11367, arxiv:2604.23130, arxiv:2606.18322, arxiv:2503.14530, arxiv:2511.00029, arxiv:2404.02151, arxiv:2508.15182, arxiv:2402.16006; leaving: arxiv:2406.04093, arxiv:2512.11949, arxiv:2404.14082, arxiv:2410.19278, arxiv:2509.22067, arxiv:2506.11687, arxiv:1608.05100, arxiv:2607.08883, arxiv:1612.00155, arxiv:2104.09630, arxiv:1708.03735, arxiv:2411.16162, arxiv:2506.01197, arxiv:2207.00972, arxiv:1812.03411, arxiv:2504.08729.
- Scorer wall time: score mode 0.0 s (0 passages), rerank mode 472.5 s (164 passages).


## Reading (data only)
- dev-01 (run 163933): the expected paper moves 4 -> 2 and the neighbor 2509.05350 8 -> 1; neighbor 2302.12580 moves from outside the top 25 (29) into it (24). 14 papers enter and 14 leave the top 25.
- dev-03 (run 173851): the expected paper stays outside the top 25 in both modes (82 -> 56); neighbor 2505.16004 moves 119 -> 1, neighbor 2512.11949 moves 5 -> 46 (leaves the top 25).
- Scorer time on this CPU: rerank mode 472 to 518 s per run (135 to 164 passages scored against idea + sub-questions), score mode 0 to 58 s. Only 2 replayable runs of 10 are in this table: run 110344 is skipped (no literature); the other 7 runs were not replayed in time (about 8 min each) and are still open.


# Remaining 7 runs (orchestrator, replayed 2026-12-10 with the script at 10fd92e)

Produced before 8dcaf8f changed rerank ties from retrieval order to score-mode order; affects only exact score ties.

## 20261209-114523.json (dev-01)

| role | id | score mode | rerank mode |
| --- | --- | --- | --- |
| expected | arxiv:2508.21146 | 1 | 1 |
| neighbor | arxiv:2302.12580 | not retrieved | not retrieved |
| neighbor | arxiv:2509.05350 | 7 | 2 |

- Top 25 of 37 ranked papers; entering with rerank: arxiv:1806.01246, arxiv:2603.11799, arxiv:2011.07018, arxiv:2003.10595, arxiv:1906.11798, arxiv:1909.10594; leaving: arxiv:2605.06835, arxiv:2410.07582, arxiv:1610.05820, arxiv:1909.03935, arxiv:2310.16789, arxiv:2202.06539.
- Scorer wall time: score mode 321.9 s (77 passages), rerank mode 483.2 s (127 passages).

## 20261209-121614.json (dev-01)

| role | id | score mode | rerank mode |
| --- | --- | --- | --- |
| expected | arxiv:2508.21146 | 3 | 1 |
| neighbor | arxiv:2302.12580 | 5 | 9 |
| neighbor | arxiv:2509.05350 | 1 | 3 |

- Top 25 of 46 ranked papers; entering with rerank: arxiv:2306.10308, arxiv:2506.11687, arxiv:1909.03935, arxiv:2111.09679, arxiv:2005.10881, arxiv:1610.05820, arxiv:2203.03929, arxiv:2404.02936; leaving: arxiv:2403.01218, arxiv:2503.12008, arxiv:2404.17399, arxiv:2111.08440, arxiv:2409.19798, arxiv:2310.09266, arxiv:2402.16893, arxiv:2605.06835.
- Scorer wall time: score mode 420.1 s (97 passages), rerank mode 600.3 s (136 passages).

## 20261209-123923.json (dev-01)

| role | id | score mode | rerank mode |
| --- | --- | --- | --- |
| expected | arxiv:2508.21146 | 8 | 3 |
| neighbor | arxiv:2302.12580 | 12 | 19 |
| neighbor | arxiv:2509.05350 | 2 | 5 |

- Top 25 of 39 ranked papers; entering with rerank: arxiv:2603.22987, arxiv:2311.06062, arxiv:2312.05140, arxiv:2202.06539, arxiv:2211.06550; leaving: arxiv:2403.01218, arxiv:2203.03929, arxiv:2011.07018, arxiv:2306.10308, arxiv:2312.03262.
- Scorer wall time: score mode 288.2 s (99 passages), rerank mode 404.0 s (136 passages).

## 20261209-124119.json (dev-03)

| role | id | score mode | rerank mode |
| --- | --- | --- | --- |
| expected | arxiv:2412.09565 | 7 | 3 |
| neighbor | arxiv:2505.16004 | 9 | 7 |
| neighbor | arxiv:2604.18756 | 6 | 4 |
| neighbor | arxiv:2512.11949 | 1 | 2 |
| neighbor | arxiv:2506.14261 | 8 | 1 |

- Top 25 of 43 ranked papers; entering with rerank: arxiv:2409.20089, arxiv:2410.05451, arxiv:2402.07867, arxiv:2402.09063, arxiv:2406.17092, arxiv:2310.19156, arxiv:2403.14720, arxiv:2403.05030; leaving: arxiv:2307.15043, arxiv:2309.00614, arxiv:2411.02193, arxiv:2506.19823, arxiv:2406.04093, arxiv:2404.14082, arxiv:2409.11026, arxiv:2404.09932.
- Scorer wall time: score mode 245.3 s (88 passages), rerank mode 394.8 s (131 passages).

## 20261209-140021.json (dev-01)

| role | id | score mode | rerank mode |
| --- | --- | --- | --- |
| expected | arxiv:2508.21146 | 5 | 2 |
| neighbor | arxiv:2302.12580 | 4 | 18 |
| neighbor | arxiv:2509.05350 | 10 | 4 |

- Top 25 of 49 ranked papers; entering with rerank: doi:10.1109/fmlds67896.2025.00017, doi:10.1109/icaisf70757.2026.11767339, doi:10.3390/app162311839, s2:29c90b5ea3727da4d25241dd402e3583b8cc7708, doi:10.54691/dgpq5t90, arxiv:2307.01701, arxiv:2603.10937; leaving: arxiv:2203.03929, arxiv:2310.09266, arxiv:2510.15476, arxiv:2605.30462, arxiv:2510.16037, arxiv:2601.15874, arxiv:2603.19185.
- Scorer wall time: score mode 82.3 s (23 passages), rerank mode 236.7 s (76 passages).

## 20261209-140143.json (dev-03)

| role | id | score mode | rerank mode |
| --- | --- | --- | --- |
| expected | arxiv:2412.09565 | 1 | 2 |
| neighbor | arxiv:2505.16004 | 2 | 6 |
| neighbor | arxiv:2604.18756 | 3 | 3 |
| neighbor | arxiv:2512.11949 | 8 | 10 |
| neighbor | arxiv:2506.14261 | 9 | 1 |

- Top 25 of 34 ranked papers; entering with rerank: arxiv:2605.28825, arxiv:2603.29038, arxiv:2605.21706; leaving: arxiv:2307.02483, arxiv:2602.12418, arxiv:2605.12813.
- Scorer wall time: score mode 0.0 s (0 passages), rerank mode 123.5 s (42 passages).

## 20261209-144901.json (dev-01)

| role | id | score mode | rerank mode |
| --- | --- | --- | --- |
| expected | arxiv:2508.21146 | 4 | 3 |
| neighbor | arxiv:2302.12580 | 6 | 27 (retrieved, outside top 25) |
| neighbor | arxiv:2509.05350 | 10 | 4 |

- Top 25 of 46 ranked papers; entering with rerank: doi:10.1109/fmlds67896.2025.00017, arxiv:2208.08114, s2:29c90b5ea3727da4d25241dd402e3583b8cc7708, doi:10.1109/icaisf70757.2026.11767339, doi:10.1109/icstw72326.2026.00054, arxiv:2307.01701, arxiv:2510.16037, doi:10.54254/2755-2721/2025.28248, arxiv:2504.08254, arxiv:2509.13046, arxiv:2603.10937; leaving: arxiv:1802.04889, arxiv:2302.12580, arxiv:2203.03929, arxiv:2310.09266, arxiv:1610.05820, arxiv:2510.15476, arxiv:2103.07853, arxiv:2406.06443, arxiv:2311.06062, arxiv:2003.10595, arxiv:2211.06550.
- Scorer wall time: score mode 110.8 s (29 passages), rerank mode 292.7 s (80 passages).


# Summary over all 9 replayed runs (orchestrator, data only)

Expected-id rank, score -> rerank:
| run | idea | score | rerank |
|---|---|---|---|
| 114523 | dev-01 | 1 | 1 |
| 121614 | dev-01 | 3 | 1 |
| 123923 | dev-01 | 8 | 3 |
| 140021 | dev-01 | 5 | 2 |
| 144901 | dev-01 | 4 | 3 |
| 163933 | dev-01 | 4 | 2 |
| 124119 | dev-03 | 7 | 3 |
| 140143 | dev-03 | 1 | 2 |
| 173851 | dev-03 | 82 | 56 |

- Expected id: rerank equal or better in 8 of 9 runs (worse in 140143: 1 -> 2). Outside the top 25 only in 173851 (the largest literature, 158 ranked papers), in both modes.
- Neighbor 2302.12580 (dev-01) gets worse under rerank in 4 of 5 runs where retrieved (5->9, 12->19, 4->18, 6->27); neighbor 2506.14261 (dev-03) gets better in all 3 (8->1, 9->1, 152->38).
- Scorer time per run on this CPU: rerank 124 to 600 s; score 0 to 420 s (score mode also scores passages of papers over the per-paper cap).

judge_max_papers by Chris's rule, ceil(1.5 x worst rank of any expected/neighbor id across replayed runs), clamped to [15, 30]:
- score mode: worst rank 152 (2506.14261, run 173851) -> 228 -> **30**
- rerank mode: worst rank 56 (2412.09565, run 173851) -> 84 -> **30**
- without run 173851 (sensitivity): score worst 29 -> 44 -> 30; rerank worst 27 -> 41 -> 30.
Result: 30 in every case; Chris confirms.
