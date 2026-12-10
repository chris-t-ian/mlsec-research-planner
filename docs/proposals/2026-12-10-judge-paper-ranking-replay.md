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
