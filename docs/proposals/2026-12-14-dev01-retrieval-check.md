# dev-01 retrieval check (2026-12-14, stream A, offline, free)

Spec: docs/orchestrator/specs/2026-12-14-stream-a-dev01-retrieval-check.md. Script: `scripts/check_dev01_retrieval.py --root <runs>/bakeoff --root <runs>/e2e` (default `--scorer local-focus`); the generated report is appended below unchanged. No network, no LLM, no key, no ingest, no index write.

## Conclusion

Neither (a), (b) nor (c) for the 8 bake-off runs: the Adult evidence is in the local KB but was **never retrieved**. Call it (d): in the KB, not retrieved.

1. **The judge's `target` answer is rule-conform for what it is shown.** In none of the 8 bake-off runs (the 7 replay contexts plus deepseek-v4-flash r1/r2; 8 of 14 analysed runs) does a retrieved passage of arxiv:2508.21146 mention Adult. In 7 of 8 it also shows no passage naming TVAE (the exception: v4.1 r1 retrieved 19:0, TVAE, but rank 6 in the paper, cut at 3). The judge sees Gen-LRA vs DCR text (34:0, 1:1, 7:0, abstract) and no statement about the TVAE/Adult setting, so "specific dataset/generator combination: TVAE on Adult" is a faithful uncovered dimension. This is not a prompt problem for these runs (so not (c)).
2. **Not (a): the evidence exists in the KB.** arxiv:2508.21146 is in the local KB with full text: 98 chunks, 98 451 characters, all 98 also in the Chroma index (checked on a copy of data/index/chroma in scratch; the original was not opened). Three chunks mention Adult: `#5:0` (Related Works: TVAE, Adult, DCR), `#36:0` (Appendix, Benchmarking Datasets References), `#37:0` (Appendix: Ablations). `#35:0` (architecture descriptions) and `#19:0` (Baselines) name TVAE/CTGAN.
3. **Not (b) for the bake-off runs: nothing to cut.** Adult chunks retrieved in 0 of 8 bake-off runs, so the counterfactual cannot help them: judge_max_passages_per_paper 1 to 5 gives 0 Adult passages in the context in all 8 runs. `#36:0` and `#37:0` were retrieved in 0 of 14 runs at all; `#5:0` in 3 of 14 (all stored e2e runs of Dec 9). The Dec 10 finding (no Adult passage in 8 runs) is confirmed and extended: not in 14.
4. **(b) does exist in the older Dec 9 e2e runs (3 of 6 analysed), as a minor effect.** There `#5:0` was retrieved, and with today's code it reaches the context at cap 2 (114523), cap 4 (121614) and cap 1 (123923). Caveats: the stored contexts of these runs were built by older code/settings (rebuild ok = no for 4 of 6), none of the three stored contexts contained it, and these runs are older than the bake-off. So raising the cap helps only a path that the current bake-off retrieval does not reach.
5. **Where it is lost: the retrieval stage, not the judge context. Candidate loss points are three, not one.** The planner's local KB source uses `sources.local_kb.strategy: hybrid` (config/settings.yaml), which inherits `fetch_k: 30`, `rerank_k: 15` and `max_chunks_per_paper: 2` from config/strategies.yaml (applied in `select_chunks`, retrieval/strategies.py), and the planner's `lit_top_k=10`. So one query returns at most 2 chunks of arxiv:2508.21146, and the generic chunks that win (34:0 retrieved in 13 runs, 7:0 in 8, 1:1 in 5) probably take those 2 slots before an Adult chunk can; a higher lit_top_k alone may not help. 3 to 10 of the 54 queries per bake-off run name Adult, yet no Adult chunk came back. The stored data cannot say which of the three cut it: findings hold the pooled passages of a sub-question (several queries), not per-query results. What the stored data does show (12 bake-off runs of dev-01 with findings, 72 findings entries): 61 entries contain no chunk of 2508.21146, 11 contain 1 to 4 (3 or 4 = at least two queries at 2 per query, consistent with the per-paper cap), and none of the 72 contains an Adult mention.

Judge consequence: verdicts partially_done / target on dev-01 are mostly right given the evidence the retriever hands over; the 11/21 already_done rate reflects retrieval, not the judge prompt. Judge prompt iteration (section 4) on dev-01 would train the judge to over-reach, which conflicts with the quote rule.

## Options

| Option | Cost | Who decides |
| --- | --- | --- |
| A. Retrieval parameters. Candidates: `planner.lit_top_k` (10 to 15 or 20; section 3 range 5 to 20), `max_chunks_per_paper` (2 to 3 or 4) and `fetch_k` (30) of the hybrid strategy. Untested here: whether `#36:0`/`#37:0`/`#5:0` enter the local KB result for the worker queries. Free offline check: run the local KB search (embeddings + BM25, no LLM) with the stored queries (stored in the findings) varying all three (lit_top_k 10/15/20, max_chunks_per_paper 2/3/4, fetch_k 30/60) and count the Adult chunks of 2508.21146 returned per query. It also shows per query how many chunks of the paper were returned vs the cap. A follow-up script, not done here (CPU, about 1 h). | offline check free; lit_top_k: section 3, acceptance T4 needs at least 3 paid repeats per dev idea (Chris's go while section 5 is inactive). `max_chunks_per_paper` and `fetch_k` are not in the section 3 table and config/strategies.yaml is shared config changed only on main: Chris decides |
| B. Raise `judge_max_passages_per_paper` to 4 or 5. Helps only when the Adult chunk is already retrieved (3 e2e runs; 0 bake-off runs). Not recommended as the fix for dev-01. It also lengthens the judge prompt (T5 budget check). | paid repeats | Chris (go) |
| C. Query formulation: workers could name the dataset/model of the idea per sub-question (planner/worker prompts, Chris-owned text; section 4 only after he activates it for worker prompts). | paid repeats | Chris |
| D. KB content: ingest is Chris only. Not needed for this paper (full text present). | none | Chris |
| E. Treat dev-01 as "retrieval-limited": keep acceptable_verdicts, report partially_done/target as the correct reading of the evidence at 11/21. Benchmark labels are Chris-only. | none | Chris |

Recommended: the A offline check first (free, all three parameters), then decide on paid repeats; do not touch the judge prompt for dev-01.

## Caveats

- Stored literature is the current-pivot MergedLiterature of the final checkpoint (all 14 runs: pivot 0). Runs with Dec 10 older code differ (rebuild ok flag). 5 stored runs have no merged literature and are skipped.
- Counterfactual uses the real build_judge_context with the run's passage scorer (local bge-reranker-base, cached weights, offline) over the passages of E and N papers only; other papers' passages get a dummy score (their cut does not affect E's). A full pass over every passage took about 4 min per run on this machine (cross-encoder on CPU over about 160 passages times 5 to 6 queries); about 1 h for 14 runs. The focus-only pass took about 17 min CPU.
- `rebuild ok = yes` for all 8 bake-off runs: today's build_judge_context reproduces the stored judge context for the E/N papers.

---

# Retrieval check dev-01 (generated by scripts/check_dev01_retrieval.py)

Settings: judge_max_passages_per_paper=3, judge_max_papers=30, paper ranking=score, lit_top_k=10, passage scorer=cross-encoder. Runs analysed: 14; skipped: 5.

Idea: Does a local likelihood-ratio membership inference attack beat distance-to-closest-record (DCR) attacks on synthetic tabular data from TVAE trained on Adult?
E = arxiv:2508.21146; N = arxiv:2302.12580, arxiv:2509.05350
Term flags: Adult = /\badult\b/i, TVAE = /\btvae\b/i, CTGAN = /\bctgan\b/i, LR = /likelihood[- ]ratio|\bgen-lra\b|\blra\b/i, DCR = /\bdcr\b|distance[- ]to[- ]closest/i

## Local KB (processed chunk files)

- arxiv:2508.21146: 98 chunks, 98451 characters of full text; Adult-mentioning chunks: 3.

| chunk | section | chars | terms | retrieved in runs (of 14) |
| --- | --- | --- | --- | --- |
| arxiv:2508.21146#0:0 | Abstract | 1763 | LR | 5 |
| arxiv:2508.21146#1:0 | Introduction | 1584 | - | 3 |
| arxiv:2508.21146#1:1 | Introduction | 1894 | LR | 5 |
| arxiv:2508.21146#1:2 | Introduction | 1737 | LR | 2 |
| arxiv:2508.21146#2:0 | Membership Inference Attacks Preliminaries | 373 | - | 2 |
| arxiv:2508.21146#5:0 | Related Works > Assessing Overfitting in Tabular Generative Models | 1803 | Adult, TVAE, DCR | 3 |
| arxiv:2508.21146#6:0 | Related Works > MIAs for Tabular Generative Models | 785 | LR | 2 |
| arxiv:2508.21146#6:1 | Related Works > MIAs for Tabular Generative Models | 1674 | LR | 5 |
| arxiv:2508.21146#6:2 | Related Works > MIAs for Tabular Generative Models | 842 | LR | 0 |
| arxiv:2508.21146#7:0 | Generative Likelihood Ratio Attack | 1341 | LR | 8 |
| arxiv:2508.21146#8:0 | Generative Likelihood Ratio Attack > Empirical Influence Functions | 1344 | LR | 0 |
| arxiv:2508.21146#9:0 | Generative Likelihood Ratio Attack > Likelihood Influence as an Attack Surface | 1280 | LR | 0 |
| arxiv:2508.21146#9:1 | Generative Likelihood Ratio Attack > Likelihood Influence as an Attack Surface | 1217 | LR | 0 |
| arxiv:2508.21146#10:0 | Generative Likelihood Ratio Attack > Justification of the Log-Likelihood Ratio | 1620 | LR | 1 |
| arxiv:2508.21146#10:1 | Generative Likelihood Ratio Attack > Justification of the Log-Likelihood Ratio | 1036 | LR, DCR | 2 |
| arxiv:2508.21146#11:0 | Generative Likelihood Ratio Attack > Closed-Form Characterization of the Attack Score | 1142 | LR | 0 |
| arxiv:2508.21146#11:1 | Generative Likelihood Ratio Attack > Closed-Form Characterization of the Attack Score | 585 | LR | 0 |
| arxiv:2508.21146#11:2 | Generative Likelihood Ratio Attack > Closed-Form Characterization of the Attack Score | 1162 | LR | 0 |
| arxiv:2508.21146#12:0 | Generative Likelihood Ratio Attack > Power Under a Local Overfitting Model | 1003 | LR | 0 |
| arxiv:2508.21146#12:1 | Generative Likelihood Ratio Attack > Power Under a Local Overfitting Model | 1081 | LR | 0 |
| arxiv:2508.21146#12:2 | Generative Likelihood Ratio Attack > Power Under a Local Overfitting Model | 1109 | LR | 0 |
| arxiv:2508.21146#12:4 | Generative Likelihood Ratio Attack > Power Under a Local Overfitting Model | 176 | LR | 0 |
| arxiv:2508.21146#13:0 | Generative Likelihood Ratio Attack > Implementation Choices | 1023 | LR | 0 |
| arxiv:2508.21146#13:1 | Generative Likelihood Ratio Attack > Implementation Choices | 1184 | LR | 0 |
| arxiv:2508.21146#13:2 | Generative Likelihood Ratio Attack > Implementation Choices | 903 | LR | 0 |
| arxiv:2508.21146#14:0 | Simulation Study | 579 | LR | 0 |
| arxiv:2508.21146#15:1 | Simulation Study > Simulation Design | 1116 | LR, DCR | 0 |
| arxiv:2508.21146#16:0 | Simulation Study > Simulation Results | 1392 | LR, DCR | 0 |
| arxiv:2508.21146#16:1 | Simulation Study > Simulation Results | 1298 | LR, DCR | 0 |
| arxiv:2508.21146#16:2 | Simulation Study > Simulation Results | 624 | LR, DCR | 2 |
| arxiv:2508.21146#16:3 | Simulation Study > Simulation Results | 1383 | LR, DCR | 0 |
| arxiv:2508.21146#16:4 | Simulation Study > Simulation Results | 1196 | LR, DCR | 1 |
| arxiv:2508.21146#16:5 | Simulation Study > Simulation Results | 1245 | LR, DCR | 0 |
| arxiv:2508.21146#16:6 | Simulation Study > Simulation Results | 1207 | LR | 0 |
| arxiv:2508.21146#16:7 | Simulation Study > Simulation Results | 640 | LR, DCR | 0 |
| arxiv:2508.21146#16:8 | Simulation Study > Simulation Results | 584 | DCR | 0 |
| arxiv:2508.21146#17:0 | Experiments | 840 | LR | 2 |
| arxiv:2508.21146#18:0 | Experiments > Benchmark Setup | 1170 | LR | 2 |
| arxiv:2508.21146#19:0 | Experiments > Baselines | 1027 | TVAE, CTGAN, LR, DCR | 1 |
| arxiv:2508.21146#21:0 | Experiment Results > Aggregate Ranking | 1338 | LR, DCR | 1 |
| arxiv:2508.21146#21:1 | Experiment Results > Aggregate Ranking | 789 | LR, DCR | 0 |
| arxiv:2508.21146#22:0 | Experiment Results > Performance on the Most Vulnerable Runs | 1042 | LR, DCR | 0 |
| arxiv:2508.21146#22:1 | Experiment Results > Performance on the Most Vulnerable Runs | 555 | LR | 0 |
| arxiv:2508.21146#22:2 | Experiment Results > Performance on the Most Vulnerable Runs | 1159 | LR | 0 |
| arxiv:2508.21146#22:3 | Experiment Results > Performance on the Most Vulnerable Runs | 1282 | TVAE, CTGAN, LR | 0 |
| arxiv:2508.21146#23:0 | Experiment Results > Deep Learning Density Estimation | 1594 | LR | 0 |
| arxiv:2508.21146#23:1 | Experiment Results > Deep Learning Density Estimation | 729 | LR | 0 |
| arxiv:2508.21146#24:0 | Experiment Results > Privacy-Utility Trade-off | 1373 | LR | 1 |
| arxiv:2508.21146#25:0 | Discussion > Interpreting the Benchmark | 1675 | LR | 0 |
| arxiv:2508.21146#25:1 | Discussion > Interpreting the Benchmark | 1600 | LR | 0 |
| arxiv:2508.21146#27:0 | Discussion > Limitations | 1604 | LR | 0 |
| arxiv:2508.21146#27:1 | Discussion > Limitations | 1104 | LR | 1 |
| arxiv:2508.21146#28:0 | Conclusion | 1493 | LR, DCR | 1 |
| arxiv:2508.21146#28:1 | Conclusion | 1109 | LR | 0 |
| arxiv:2508.21146#29:0 | Ethical Considerations | 1547 | LR | 4 |
| arxiv:2508.21146#29:1 | Ethical Considerations | 1209 | LR | 0 |
| arxiv:2508.21146#31:0 | Appendix: Proofs and Supporting Results > Proof of Theorem [ref] (Invariance) | 695 | LR | 0 |
| arxiv:2508.21146#31:1 | Appendix: Proofs and Supporting Results > Proof of Theorem [ref] (Invariance) | 813 | LR | 0 |
| arxiv:2508.21146#34:0 | Appendix: Experiments/ Replication Details > MIAs for Generative Models Descriptions | 1236 | DCR | 13 |
| arxiv:2508.21146#34:1 | Appendix: Experiments/ Replication Details > MIAs for Generative Models Descriptions | 1043 | - | 4 |
| arxiv:2508.21146#35:0 | Appendix: Experiments/ Replication Details > Generative Model Architecture Descriptions | 1723 | TVAE, CTGAN | 2 |
| arxiv:2508.21146#35:1 | Appendix: Experiments/ Replication Details > Generative Model Architecture Descriptions | 598 | - | 1 |
| arxiv:2508.21146#36:0 | Appendix: Experiments/ Replication Details > Benchmarking Datasets References | 1160 | Adult | 0 |
| arxiv:2508.21146#37:0 | Appendix: Ablations | 1130 | Adult, LR | 0 |
| arxiv:2508.21146#38:0 | Appendix: Ablations > Gen-LRA Encoding | 1290 | LR | 0 |
| arxiv:2508.21146#39:0 | Appendix: Ablations > Deep Learning Estimation | 1044 | LR | 0 |
| arxiv:2508.21146#40:0 | Appendix: Ablations > Ablation: Different $k$ sizes | 1011 | CTGAN, LR | 0 |
| arxiv:2508.21146#40:1 | Appendix: Ablations > Ablation: Different $k$ sizes | 395 | TVAE | 0 |
| arxiv:2508.21146#41:0 | Appendix: Additional Figures | 854 | LR, DCR | 0 |
| arxiv:2508.21146#41:1 | Appendix: Additional Figures | 573 | DCR | 0 |

Only chunks that mention a term or were retrieved are listed.

## Per run

Rank = paper rank inside the stored judge context (`-` = not in it). Adult passages = passages of E whose text mentions Adult. `rebuild ok` = the real build_judge_context on the stored literature with today's settings reproduces the stored context. Queries = all worker queries of the run (any pivot) / those naming Adult.

| run | pivot | pool | E retrieved | E sources | E rank | N ranks | Adult passages retrieved | in judge context | rebuild ok | queries (Adult) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | 0 | 130 | yes | arxiv/abstract, local_kb/chunk | 1 | 6 12 | 0 | 0 | yes | 54 (3) |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | 0 | 164 | yes | arxiv/abstract, local_kb/chunk | 6 | 22 11 | 0 | 0 | yes | 54 (3) |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | 0 | 165 | yes | arxiv/abstract, local_kb/chunk | 2 | - 3 | 0 | 0 | yes | 54 (10) |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r2-20261210-163330 | 0 | 123 | yes | arxiv/abstract | 16 | - 26 | 0 | 0 | yes | 54 (4) |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261211-110705 | 0 | 130 | yes | arxiv/abstract, local_kb/chunk | 1 | - 5 | 0 | 0 | yes | 54 (8) |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261211-110705 | 0 | 115 | yes | arxiv/abstract, local_kb/chunk | 7 | - 9 | 0 | 0 | yes | 54 (7) |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705 | 0 | 138 | yes | arxiv/abstract, local_kb/chunk | 1 | - 3 | 0 | 0 | yes | 54 (3) |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261211-110705 | 0 | 133 | yes | arxiv/abstract, local_kb/chunk | 2 | - 4 | 0 | 0 | yes | 54 (4) |
| e2e/20261209-114523 | 0 | 37 | yes | local_kb/chunk | 1 | - 7 | 1 | 0 | no | 18 (3) |
| e2e/20261209-121614 | 0 | 46 | yes | local_kb/chunk | 3 | 5 1 | 1 | 0 | no | 18 (1) |
| e2e/20261209-123923 | 0 | 39 | yes | local_kb/chunk | 8 | 12 2 | 1 | 0 | no | 18 (2) |
| e2e/20261209-140021 | 0 | 49 | yes | arxiv/abstract, local_kb/chunk | 5 | 4 10 | 0 | 0 | no | 18 (3) |
| e2e/20261209-144901 | 0 | 46 | yes | local_kb/chunk | 4 | 6 10 | 0 | 0 | yes | 18 (3) |
| e2e/20261209-163933 | 0 | 115 | yes | local_kb/chunk, semantic_scholar/abstract | 4 | - 8 | 0 | 0 | no | 54 (7) |

## Passages of E and N papers per run

Rank in paper = position in the judge's selection order (relevance order of the scorer when the paper has more passages than the cap, else source score); the first judge_max_passages_per_paper enter the context. Paper rank = rank in the full score ranking of the pool.

| run | paper | role | passage | source | kind | chars | score | terms | paper rank | rank in paper | in judge context |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#abstract | arxiv | abstract | 1843 | - | LR | 1 | 1 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#1:1 | local_kb | chunk | 1894 | 0.0289 | LR | 1 | 2 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#7:0 | local_kb | chunk | 1341 | 0.0285 | LR | 1 | 3 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#34:0 | local_kb | chunk | 1236 | 0.0325 | DCR | 1 | 4 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#29:0 | local_kb | chunk | 1547 | 0.0244 | LR | 1 | 5 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#1:0 | local_kb | chunk | 1584 | 0.0227 | - | 1 | 6 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#6:1 | local_kb | chunk | 1674 | 0.0310 | LR | 1 | 7 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#34:1 | local_kb | chunk | 1043 | 0.0309 | - | 1 | 8 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2302.12580 | N | arxiv:2302.12580#abstract | arxiv | abstract | 1633 | - | - | 6 | 1 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2302.12580 | N | arxiv:2302.12580#2:2 | local_kb | chunk | 807 | 0.0315 | - | 6 | 2 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2302.12580 | N | arxiv:2302.12580#5:0 | local_kb | chunk | 934 | 0.0297 | - | 6 | 3 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2509.05350 | N | arxiv:2509.05350#abstract | arxiv | abstract | 998 | - | - | 12 | 1 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2509.05350 | N | arxiv:2509.05350#1:0 | local_kb | chunk | 1873 | 0.0285 | - | 12 | 2 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2509.05350 | N | arxiv:2509.05350#5:0 | local_kb | chunk | 1018 | 0.0282 | DCR | 12 | 3 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2509.05350 | N | arxiv:2509.05350#4:1 | local_kb | chunk | 845 | 0.0159 | LR, DCR | 12 | 4 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2509.05350 | N | arxiv:2509.05350#2:0 | local_kb | chunk | 1172 | 0.0159 | - | 12 | 5 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | arxiv:2509.05350 | N | arxiv:2509.05350#5:1 | local_kb | chunk | 1282 | 0.0290 | - | 12 | 6 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#1:1 | local_kb | chunk | 1894 | 0.0294 | LR | 6 | 1 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#abstract | arxiv | abstract | 1843 | - | LR | 6 | 2 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#34:0 | local_kb | chunk | 1236 | 0.0292 | DCR | 6 | 3 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#7:0 | local_kb | chunk | 1341 | 0.0274 | LR | 6 | 4 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#6:0 | local_kb | chunk | 785 | 0.0278 | LR | 6 | 5 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#10:0 | local_kb | chunk | 1620 | 0.0308 | LR | 6 | 6 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | arxiv:2302.12580 | N | arxiv:2302.12580#abstract | arxiv | abstract | 1633 | - | - | 22 | 1 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | arxiv:2302.12580 | N | arxiv:2302.12580#9:0 | local_kb | chunk | 1179 | 0.0161 | TVAE | 22 | 2 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | arxiv:2509.05350 | N | arxiv:2509.05350#abstract | arxiv | abstract | 998 | - | - | 11 | 1 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | arxiv:2509.05350 | N | arxiv:2509.05350#4:1 | local_kb | chunk | 845 | 0.0164 | LR, DCR | 11 | 2 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | arxiv:2509.05350 | N | arxiv:2509.05350#1:0 | local_kb | chunk | 1873 | 0.0278 | - | 11 | 3 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | arxiv:2509.05350 | N | arxiv:2509.05350#5:3 | local_kb | chunk | 707 | 0.0263 | LR | 11 | 4 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#34:0 | local_kb | chunk | 1236 | 0.0323 | DCR | 2 | 1 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#1:1 | local_kb | chunk | 1894 | 0.0320 | LR | 2 | 2 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#abstract | arxiv | abstract | 1843 | - | LR | 2 | 3 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#7:0 | local_kb | chunk | 1341 | 0.0267 | LR | 2 | 4 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#0:0 | local_kb | chunk | 1763 | 0.0320 | LR | 2 | 5 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#19:0 | local_kb | chunk | 1027 | 0.0156 | TVAE, CTGAN, LR, DCR | 2 | 6 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | arxiv:2302.12580 | N | arxiv:2302.12580#abstract | arxiv | abstract | 1633 | - | - | 126 | 1 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | arxiv:2509.05350 | N | arxiv:2509.05350#5:0 | local_kb | chunk | 1018 | 0.0313 | DCR | 3 | 1 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | arxiv:2509.05350 | N | arxiv:2509.05350#abstract | openalex | abstract | 1000 | - | - | 3 | 2 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | arxiv:2509.05350 | N | arxiv:2509.05350#5:2 | local_kb | chunk | 789 | 0.0156 | - | 3 | 3 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r2-20261210-163330 | arxiv:2508.21146 | E | arxiv:2508.21146#abstract | arxiv | abstract | 1843 | - | LR | 16 | 1 | yes |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r2-20261210-163330 | arxiv:2302.12580 | N | arxiv:2302.12580#abstract | openalex | abstract | 1633 | - | - | 75 | 1 | no |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r2-20261210-163330 | arxiv:2509.05350 | N | arxiv:2509.05350#abstract | arxiv | abstract | 998 | - | - | 26 | 1 | yes |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261211-110705 | arxiv:2508.21146 | E | arxiv:2508.21146#34:0 | local_kb | chunk | 1236 | 0.0325 | DCR | 1 | 1 | yes |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261211-110705 | arxiv:2508.21146 | E | arxiv:2508.21146#abstract | arxiv | abstract | 1843 | - | LR | 1 | 2 | yes |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261211-110705 | arxiv:2302.12580 | N | arxiv:2302.12580#abstract | openalex | abstract | 1633 | - | - | 120 | 1 | no |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261211-110705 | arxiv:2509.05350 | N | arxiv:2509.05350#5:0 | local_kb | chunk | 1018 | 0.0315 | DCR | 5 | 1 | yes |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261211-110705 | arxiv:2509.05350 | N | arxiv:2509.05350#abstract | arxiv | abstract | 998 | - | - | 5 | 2 | yes |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261211-110705 | arxiv:2508.21146 | E | arxiv:2508.21146#34:0 | local_kb | chunk | 1236 | 0.0312 | DCR | 7 | 1 | yes |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261211-110705 | arxiv:2508.21146 | E | arxiv:2508.21146#abstract | arxiv | abstract | 1843 | - | LR | 7 | 2 | yes |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261211-110705 | arxiv:2508.21146 | E | arxiv:2508.21146#16:2 | local_kb | chunk | 624 | 0.0301 | LR, DCR | 7 | 3 | yes |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261211-110705 | arxiv:2302.12580 | N | arxiv:2302.12580#abstract | openalex | abstract | 1633 | - | - | 109 | 1 | no |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261211-110705 | arxiv:2509.05350 | N | arxiv:2509.05350#5:0 | local_kb | chunk | 1018 | 0.0308 | DCR | 9 | 1 | yes |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261211-110705 | arxiv:2509.05350 | N | arxiv:2509.05350#abstract | arxiv | abstract | 998 | - | - | 9 | 2 | yes |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705 | arxiv:2508.21146 | E | arxiv:2508.21146#abstract | arxiv | abstract | 1843 | - | LR | 1 | 1 | yes |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705 | arxiv:2508.21146 | E | arxiv:2508.21146#34:0 | local_kb | chunk | 1236 | 0.0297 | DCR | 1 | 2 | yes |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705 | arxiv:2508.21146 | E | arxiv:2508.21146#1:2 | local_kb | chunk | 1737 | 0.0318 | LR | 1 | 3 | yes |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705 | arxiv:2508.21146 | E | arxiv:2508.21146#21:0 | local_kb | chunk | 1338 | 0.0323 | LR, DCR | 1 | 4 | no |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705 | arxiv:2302.12580 | N | arxiv:2302.12580#abstract | arxiv | abstract | 1633 | - | - | 120 | 1 | no |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705 | arxiv:2509.05350 | N | arxiv:2509.05350#abstract | arxiv | abstract | 998 | - | - | 3 | 1 | yes |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705 | arxiv:2509.05350 | N | arxiv:2509.05350#5:0 | local_kb | chunk | 1018 | 0.0323 | DCR | 3 | 2 | yes |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705 | arxiv:2509.05350 | N | arxiv:2509.05350#8:3 | local_kb | chunk | 1144 | 0.0141 | LR, DCR | 3 | 3 | yes |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705 | arxiv:2509.05350 | N | arxiv:2509.05350#5:3 | local_kb | chunk | 707 | 0.0286 | LR | 3 | 4 | no |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261211-110705 | arxiv:2508.21146 | E | arxiv:2508.21146#34:0 | local_kb | chunk | 1236 | 0.0323 | DCR | 2 | 1 | yes |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261211-110705 | arxiv:2508.21146 | E | arxiv:2508.21146#abstract | arxiv | abstract | 1843 | - | LR | 2 | 2 | yes |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261211-110705 | arxiv:2302.12580 | N | arxiv:2302.12580#abstract | openalex | abstract | 1633 | - | - | 116 | 1 | no |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261211-110705 | arxiv:2509.05350 | N | arxiv:2509.05350#5:0 | local_kb | chunk | 1018 | 0.0313 | DCR | 4 | 1 | yes |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261211-110705 | arxiv:2509.05350 | N | arxiv:2509.05350#abstract | arxiv | abstract | 998 | - | - | 4 | 2 | yes |
| e2e/20261209-114523 | arxiv:2508.21146 | E | arxiv:2508.21146#34:0 | local_kb | chunk | 1236 | 0.0325 | DCR | 1 | 1 | yes |
| e2e/20261209-114523 | arxiv:2508.21146 | E | arxiv:2508.21146#5:0 | local_kb | chunk | 1803 | 0.0288 | Adult, TVAE, DCR | 1 | 2 | no |
| e2e/20261209-114523 | arxiv:2508.21146 | E | arxiv:2508.21146#7:0 | local_kb | chunk | 1341 | 0.0315 | LR | 1 | 3 | yes |
| e2e/20261209-114523 | arxiv:2508.21146 | E | arxiv:2508.21146#0:0 | local_kb | chunk | 1763 | 0.0277 | LR | 1 | 4 | no |
| e2e/20261209-114523 | arxiv:2508.21146 | E | arxiv:2508.21146#2:0 | local_kb | chunk | 373 | 0.0328 | - | 1 | 5 | yes |
| e2e/20261209-114523 | arxiv:2508.21146 | E | arxiv:2508.21146#35:0 | local_kb | chunk | 1723 | 0.0306 | TVAE, CTGAN | 1 | 6 | no |
| e2e/20261209-114523 | arxiv:2508.21146 | E | arxiv:2508.21146#17:0 | local_kb | chunk | 840 | 0.0164 | LR | 1 | 7 | no |
| e2e/20261209-114523 | arxiv:2508.21146 | E | arxiv:2508.21146#35:1 | local_kb | chunk | 598 | 0.0275 | - | 1 | 8 | no |
| e2e/20261209-114523 | arxiv:2509.05350 | N | arxiv:2509.05350#5:0 | local_kb | chunk | 1018 | 0.0317 | DCR | 7 | 1 | yes |
| e2e/20261209-114523 | arxiv:2509.05350 | N | arxiv:2509.05350#4:1 | local_kb | chunk | 845 | 0.0154 | LR, DCR | 7 | 2 | no |
| e2e/20261209-114523 | arxiv:2509.05350 | N | arxiv:2509.05350#1:2 | local_kb | chunk | 1603 | 0.0240 | - | 7 | 3 | no |
| e2e/20261209-114523 | arxiv:2509.05350 | N | arxiv:2509.05350#1:1 | local_kb | chunk | 1788 | 0.0159 | - | 7 | 4 | no |
| e2e/20261209-114523 | arxiv:2509.05350 | N | arxiv:2509.05350#17:0 | local_kb | chunk | 2032 | 0.0125 | - | 7 | 5 | no |
| e2e/20261209-114523 | arxiv:2509.05350 | N | arxiv:2509.05350#5:3 | local_kb | chunk | 707 | 0.0149 | LR | 7 | 6 | no |
| e2e/20261209-114523 | arxiv:2509.05350 | N | arxiv:2509.05350#8:0 | local_kb | chunk | 1497 | 0.0246 | TVAE | 7 | 7 | no |
| e2e/20261209-114523 | arxiv:2509.05350 | N | arxiv:2509.05350#2:1 | local_kb | chunk | 701 | 0.0289 | - | 7 | 8 | yes |
| e2e/20261209-114523 | arxiv:2509.05350 | N | arxiv:2509.05350#4:0 | local_kb | chunk | 1708 | 0.0260 | - | 7 | 9 | yes |
| e2e/20261209-121614 | arxiv:2508.21146 | E | arxiv:2508.21146#28:0 | local_kb | chunk | 1493 | 0.0275 | LR, DCR | 3 | 1 | no |
| e2e/20261209-121614 | arxiv:2508.21146 | E | arxiv:2508.21146#29:0 | local_kb | chunk | 1547 | 0.0271 | LR | 3 | 2 | no |
| e2e/20261209-121614 | arxiv:2508.21146 | E | arxiv:2508.21146#34:0 | local_kb | chunk | 1236 | 0.0275 | DCR | 3 | 3 | no |
| e2e/20261209-121614 | arxiv:2508.21146 | E | arxiv:2508.21146#5:0 | local_kb | chunk | 1803 | 0.0278 | Adult, TVAE, DCR | 3 | 4 | no |
| e2e/20261209-121614 | arxiv:2508.21146 | E | arxiv:2508.21146#0:0 | local_kb | chunk | 1763 | 0.0308 | LR | 3 | 5 | yes |
| e2e/20261209-121614 | arxiv:2508.21146 | E | arxiv:2508.21146#6:1 | local_kb | chunk | 1674 | 0.0300 | LR | 3 | 6 | yes |
| e2e/20261209-121614 | arxiv:2508.21146 | E | arxiv:2508.21146#35:0 | local_kb | chunk | 1723 | 0.0325 | TVAE, CTGAN | 3 | 7 | yes |
| e2e/20261209-121614 | arxiv:2508.21146 | E | arxiv:2508.21146#18:0 | local_kb | chunk | 1170 | 0.0277 | LR | 3 | 8 | no |
| e2e/20261209-121614 | arxiv:2508.21146 | E | arxiv:2508.21146#34:1 | local_kb | chunk | 1043 | 0.0286 | - | 3 | 9 | no |
| e2e/20261209-121614 | arxiv:2508.21146 | E | arxiv:2508.21146#27:1 | local_kb | chunk | 1104 | 0.0267 | LR | 3 | 10 | no |
| e2e/20261209-121614 | arxiv:2302.12580 | N | arxiv:2302.12580#2:2 | local_kb | chunk | 807 | 0.0325 | - | 5 | 1 | yes |
| e2e/20261209-121614 | arxiv:2302.12580 | N | arxiv:2302.12580#0:0 | local_kb | chunk | 1541 | 0.0291 | - | 5 | 2 | yes |
| e2e/20261209-121614 | arxiv:2302.12580 | N | arxiv:2302.12580#11:0 | local_kb | chunk | 1458 | 0.0279 | TVAE | 5 | 3 | no |
| e2e/20261209-121614 | arxiv:2302.12580 | N | arxiv:2302.12580#12:0 | local_kb | chunk | 1243 | 0.0290 | TVAE, CTGAN | 5 | 4 | yes |
| e2e/20261209-121614 | arxiv:2302.12580 | N | arxiv:2302.12580#9:0 | local_kb | chunk | 1179 | 0.0288 | TVAE | 5 | 5 | no |
| e2e/20261209-121614 | arxiv:2302.12580 | N | arxiv:2302.12580#6:0 | local_kb | chunk | 781 | 0.0156 | - | 5 | 6 | no |
| e2e/20261209-121614 | arxiv:2509.05350 | N | arxiv:2509.05350#5:0 | local_kb | chunk | 1018 | 0.0328 | DCR | 1 | 1 | yes |
| e2e/20261209-121614 | arxiv:2509.05350 | N | arxiv:2509.05350#1:0 | local_kb | chunk | 1873 | 0.0289 | - | 1 | 2 | no |
| e2e/20261209-121614 | arxiv:2509.05350 | N | arxiv:2509.05350#4:1 | local_kb | chunk | 845 | 0.0154 | LR, DCR | 1 | 3 | no |
| e2e/20261209-121614 | arxiv:2509.05350 | N | arxiv:2509.05350#0:0 | local_kb | chunk | 997 | 0.0164 | - | 1 | 4 | no |
| e2e/20261209-121614 | arxiv:2509.05350 | N | arxiv:2509.05350#1:1 | local_kb | chunk | 1788 | 0.0257 | - | 1 | 5 | no |
| e2e/20261209-121614 | arxiv:2509.05350 | N | arxiv:2509.05350#5:1 | local_kb | chunk | 1282 | 0.0288 | - | 1 | 6 | no |
| e2e/20261209-121614 | arxiv:2509.05350 | N | arxiv:2509.05350#5:3 | local_kb | chunk | 707 | 0.0306 | LR | 1 | 7 | yes |
| e2e/20261209-121614 | arxiv:2509.05350 | N | arxiv:2509.05350#22:0 | local_kb | chunk | 544 | 0.0308 | LR, DCR | 1 | 8 | yes |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#5:0 | local_kb | chunk | 1803 | 0.0125 | Adult, TVAE, DCR | 8 | 1 | no |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#34:0 | local_kb | chunk | 1236 | 0.0312 | DCR | 8 | 2 | no |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#1:1 | local_kb | chunk | 1894 | 0.0320 | LR | 8 | 3 | yes |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#29:0 | local_kb | chunk | 1547 | 0.0254 | LR | 8 | 4 | no |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#1:2 | local_kb | chunk | 1737 | 0.0313 | LR | 8 | 5 | no |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#7:0 | local_kb | chunk | 1341 | 0.0313 | LR | 8 | 6 | yes |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#1:0 | local_kb | chunk | 1584 | 0.0231 | - | 8 | 7 | no |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#6:0 | local_kb | chunk | 785 | 0.0279 | LR | 8 | 8 | no |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#2:0 | local_kb | chunk | 373 | 0.0308 | - | 8 | 9 | no |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#6:1 | local_kb | chunk | 1674 | 0.0318 | LR | 8 | 10 | yes |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#16:2 | local_kb | chunk | 624 | 0.0164 | LR, DCR | 8 | 11 | no |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#10:1 | local_kb | chunk | 1036 | 0.0161 | LR, DCR | 8 | 12 | no |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#17:0 | local_kb | chunk | 840 | 0.0164 | LR | 8 | 13 | no |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#16:4 | local_kb | chunk | 1196 | 0.0156 | LR, DCR | 8 | 14 | no |
| e2e/20261209-123923 | arxiv:2508.21146 | E | arxiv:2508.21146#18:0 | local_kb | chunk | 1170 | 0.0283 | LR | 8 | 15 | no |
| e2e/20261209-123923 | arxiv:2302.12580 | N | arxiv:2302.12580#19:0 | local_kb | chunk | 1108 | 0.0161 | - | 12 | 1 | no |
| e2e/20261209-123923 | arxiv:2302.12580 | N | arxiv:2302.12580#0:0 | local_kb | chunk | 1541 | 0.0161 | - | 12 | 2 | no |
| e2e/20261209-123923 | arxiv:2302.12580 | N | arxiv:2302.12580#5:0 | local_kb | chunk | 934 | 0.0311 | - | 12 | 3 | yes |
| e2e/20261209-123923 | arxiv:2302.12580 | N | arxiv:2302.12580#2:2 | local_kb | chunk | 807 | 0.0304 | - | 12 | 4 | yes |
| e2e/20261209-123923 | arxiv:2302.12580 | N | arxiv:2302.12580#9:0 | local_kb | chunk | 1179 | 0.0248 | TVAE | 12 | 5 | no |
| e2e/20261209-123923 | arxiv:2302.12580 | N | arxiv:2302.12580#2:0 | local_kb | chunk | 1653 | 0.0271 | - | 12 | 6 | no |
| e2e/20261209-123923 | arxiv:2302.12580 | N | arxiv:2302.12580#9:1 | local_kb | chunk | 904 | 0.0277 | - | 12 | 7 | yes |
| e2e/20261209-123923 | arxiv:2509.05350 | N | arxiv:2509.05350#5:0 | local_kb | chunk | 1018 | 0.0325 | DCR | 2 | 1 | yes |
| e2e/20261209-123923 | arxiv:2509.05350 | N | arxiv:2509.05350#4:1 | local_kb | chunk | 845 | 0.0164 | LR, DCR | 2 | 2 | no |
| e2e/20261209-123923 | arxiv:2509.05350 | N | arxiv:2509.05350#5:1 | local_kb | chunk | 1282 | 0.0299 | - | 2 | 3 | yes |
| e2e/20261209-123923 | arxiv:2509.05350 | N | arxiv:2509.05350#1:0 | local_kb | chunk | 1873 | 0.0264 | - | 2 | 4 | yes |
| e2e/20261209-123923 | arxiv:2509.05350 | N | arxiv:2509.05350#5:3 | local_kb | chunk | 707 | 0.0154 | LR | 2 | 5 | no |
| e2e/20261209-123923 | arxiv:2509.05350 | N | arxiv:2509.05350#1:1 | local_kb | chunk | 1788 | 0.0132 | - | 2 | 6 | no |
| e2e/20261209-123923 | arxiv:2509.05350 | N | arxiv:2509.05350#8:3 | local_kb | chunk | 1144 | 0.0156 | LR, DCR | 2 | 7 | no |
| e2e/20261209-123923 | arxiv:2509.05350 | N | arxiv:2509.05350#3:1 | local_kb | chunk | 1402 | 0.0149 | LR | 2 | 8 | no |
| e2e/20261209-140021 | arxiv:2508.21146 | E | arxiv:2508.21146#abstract | arxiv | abstract | 1843 | - | LR | 5 | 1 | no |
| e2e/20261209-140021 | arxiv:2508.21146 | E | arxiv:2508.21146#34:0 | local_kb | chunk | 1236 | 0.0292 | DCR | 5 | 2 | no |
| e2e/20261209-140021 | arxiv:2508.21146 | E | arxiv:2508.21146#0:0 | local_kb | chunk | 1763 | 0.0149 | LR | 5 | 3 | no |
| e2e/20261209-140021 | arxiv:2508.21146 | E | arxiv:2508.21146#7:0 | local_kb | chunk | 1341 | 0.0313 | LR | 5 | 4 | yes |
| e2e/20261209-140021 | arxiv:2508.21146 | E | arxiv:2508.21146#6:1 | local_kb | chunk | 1674 | 0.0310 | LR | 5 | 5 | yes |
| e2e/20261209-140021 | arxiv:2508.21146 | E | arxiv:2508.21146#24:0 | local_kb | chunk | 1373 | 0.0143 | LR | 5 | 6 | no |
| e2e/20261209-140021 | arxiv:2508.21146 | E | arxiv:2508.21146#34:1 | local_kb | chunk | 1043 | 0.0309 | - | 5 | 7 | yes |
| e2e/20261209-140021 | arxiv:2302.12580 | N | arxiv:2302.12580#abstract | arxiv | abstract | 1633 | - | - | 4 | 1 | yes |
| e2e/20261209-140021 | arxiv:2302.12580 | N | arxiv:2302.12580#2:2 | local_kb | chunk | 807 | 0.0315 | - | 4 | 2 | yes |
| e2e/20261209-140021 | arxiv:2302.12580 | N | arxiv:2302.12580#5:0 | local_kb | chunk | 934 | 0.0297 | - | 4 | 3 | yes |
| e2e/20261209-140021 | arxiv:2509.05350 | N | arxiv:2509.05350#abstract | arxiv | abstract | 998 | - | - | 10 | 1 | no |
| e2e/20261209-140021 | arxiv:2509.05350 | N | arxiv:2509.05350#5:0 | local_kb | chunk | 1018 | 0.0288 | DCR | 10 | 2 | yes |
| e2e/20261209-140021 | arxiv:2509.05350 | N | arxiv:2509.05350#4:1 | local_kb | chunk | 845 | 0.0164 | LR, DCR | 10 | 3 | yes |
| e2e/20261209-140021 | arxiv:2509.05350 | N | arxiv:2509.05350#5:1 | local_kb | chunk | 1282 | 0.0290 | - | 10 | 4 | yes |
| e2e/20261209-144901 | arxiv:2508.21146 | E | arxiv:2508.21146#34:0 | local_kb | chunk | 1236 | 0.0292 | DCR | 4 | 1 | yes |
| e2e/20261209-144901 | arxiv:2508.21146 | E | arxiv:2508.21146#0:0 | local_kb | chunk | 1763 | 0.0318 | LR | 4 | 2 | yes |
| e2e/20261209-144901 | arxiv:2508.21146 | E | arxiv:2508.21146#7:0 | local_kb | chunk | 1341 | 0.0313 | LR | 4 | 3 | yes |
| e2e/20261209-144901 | arxiv:2508.21146 | E | arxiv:2508.21146#1:0 | local_kb | chunk | 1584 | 0.0231 | - | 4 | 4 | no |
| e2e/20261209-144901 | arxiv:2508.21146 | E | arxiv:2508.21146#29:0 | local_kb | chunk | 1547 | 0.0254 | LR | 4 | 5 | no |
| e2e/20261209-144901 | arxiv:2508.21146 | E | arxiv:2508.21146#6:1 | local_kb | chunk | 1674 | 0.0310 | LR | 4 | 6 | no |
| e2e/20261209-144901 | arxiv:2508.21146 | E | arxiv:2508.21146#34:1 | local_kb | chunk | 1043 | 0.0309 | - | 4 | 7 | no |
| e2e/20261209-144901 | arxiv:2302.12580 | N | arxiv:2302.12580#2:2 | local_kb | chunk | 807 | 0.0135 | - | 6 | 1 | yes |
| e2e/20261209-144901 | arxiv:2302.12580 | N | arxiv:2302.12580#5:0 | local_kb | chunk | 934 | 0.0297 | - | 6 | 2 | yes |
| e2e/20261209-144901 | arxiv:2302.12580 | N | arxiv:2302.12580#9:0 | local_kb | chunk | 1179 | 0.0164 | TVAE | 6 | 3 | yes |
| e2e/20261209-144901 | arxiv:2509.05350 | N | arxiv:2509.05350#abstract | arxiv | abstract | 998 | - | - | 10 | 1 | yes |
| e2e/20261209-144901 | arxiv:2509.05350 | N | arxiv:2509.05350#4:1 | local_kb | chunk | 845 | 0.0164 | LR, DCR | 10 | 2 | yes |
| e2e/20261209-144901 | arxiv:2509.05350 | N | arxiv:2509.05350#1:0 | local_kb | chunk | 1873 | 0.0280 | - | 10 | 3 | yes |
| e2e/20261209-144901 | arxiv:2509.05350 | N | arxiv:2509.05350#5:1 | local_kb | chunk | 1282 | 0.0290 | - | 10 | 4 | no |
| e2e/20261209-144901 | arxiv:2509.05350 | N | arxiv:2509.05350#5:3 | local_kb | chunk | 707 | 0.0152 | LR | 10 | 5 | no |
| e2e/20261209-144901 | arxiv:2509.05350 | N | arxiv:2509.05350#8:3 | local_kb | chunk | 1144 | 0.0149 | LR, DCR | 10 | 6 | no |
| e2e/20261209-163933 | arxiv:2508.21146 | E | arxiv:2508.21146#abstract | semantic_scholar | abstract | 1843 | - | LR | 4 | 1 | yes |
| e2e/20261209-163933 | arxiv:2508.21146 | E | arxiv:2508.21146#1:1 | local_kb | chunk | 1894 | 0.0320 | LR | 4 | 2 | yes |
| e2e/20261209-163933 | arxiv:2508.21146 | E | arxiv:2508.21146#34:0 | local_kb | chunk | 1236 | 0.0315 | DCR | 4 | 3 | yes |
| e2e/20261209-163933 | arxiv:2508.21146 | E | arxiv:2508.21146#7:0 | local_kb | chunk | 1341 | 0.0313 | LR | 4 | 4 | no |
| e2e/20261209-163933 | arxiv:2508.21146 | E | arxiv:2508.21146#10:1 | local_kb | chunk | 1036 | 0.0164 | LR, DCR | 4 | 5 | no |
| e2e/20261209-163933 | arxiv:2302.12580 | N | arxiv:2302.12580#abstract | semantic_scholar | abstract | 1633 | - | - | 29 | 1 | no |
| e2e/20261209-163933 | arxiv:2302.12580 | N | arxiv:2302.12580#2:2 | local_kb | chunk | 807 | 0.0128 | - | 29 | 2 | no |
| e2e/20261209-163933 | arxiv:2509.05350 | N | arxiv:2509.05350#abstract | arxiv | abstract | 998 | - | - | 8 | 1 | yes |
| e2e/20261209-163933 | arxiv:2509.05350 | N | arxiv:2509.05350#5:0 | local_kb | chunk | 1018 | 0.0303 | DCR | 8 | 2 | yes |
| e2e/20261209-163933 | arxiv:2509.05350 | N | arxiv:2509.05350#4:1 | local_kb | chunk | 845 | 0.0164 | LR, DCR | 8 | 3 | yes |
| e2e/20261209-163933 | arxiv:2509.05350 | N | arxiv:2509.05350#5:3 | local_kb | chunk | 707 | 0.0152 | LR | 8 | 4 | no |
| e2e/20261209-163933 | arxiv:2509.05350 | N | arxiv:2509.05350#8:3 | local_kb | chunk | 1144 | 0.0149 | LR, DCR | 8 | 5 | no |

## Counterfactual: judge_max_passages_per_paper 1 to 5

Cell = number of Adult-mentioning passages of E in the judge context built by the real build_judge_context from the stored literature (retrieved: how many such passages the run retrieved at all).

| run | retrieved | cap 1 | cap 2 | cap 3 | cap 4 | cap 5 |
| --- | --- | --- | --- | --- | --- | --- |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r1-20261210-163330 | 0 | 0 | 0 | 0 | 0 | 0 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4-flash-20260423-dev-01-r2-20261210-163330 | 0 | 0 | 0 | 0 | 0 | 0 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r1-20261210-163330 | 0 | 0 | 0 | 0 | 0 | 0 |
| 20261210-163330/bakeoff-deepseek_deepseek-v4.1-flash-20260910-dev-01-r2-20261210-163330 | 0 | 0 | 0 | 0 | 0 | 0 |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261211-110705 | 0 | 0 | 0 | 0 | 0 | 0 |
| 20261211-110705/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261211-110705 | 0 | 0 | 0 | 0 | 0 | 0 |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261211-110705 | 0 | 0 | 0 | 0 | 0 | 0 |
| 20261211-110705/bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261211-110705 | 0 | 0 | 0 | 0 | 0 | 0 |
| e2e/20261209-114523 | 1 | 0 | 1 | 1 | 1 | 1 |
| e2e/20261209-121614 | 1 | 0 | 0 | 0 | 1 | 1 |
| e2e/20261209-123923 | 1 | 1 | 1 | 1 | 1 | 1 |
| e2e/20261209-140021 | 0 | 0 | 0 | 0 | 0 | 0 |
| e2e/20261209-144901 | 0 | 0 | 0 | 0 | 0 | 0 |
| e2e/20261209-163933 | 0 | 0 | 0 | 0 | 0 | 0 |

## Summary

- Runs: 14; expected paper retrieved: 14; with an Adult passage of E retrieved: 3; with one in the judge context: 0.
- cap 1: Adult passage of E in the judge context in 1 of 14 runs.
- cap 2: Adult passage of E in the judge context in 2 of 14 runs.
- cap 3: Adult passage of E in the judge context in 2 of 14 runs.
- cap 4: Adult passage of E in the judge context in 3 of 14 runs.
- cap 5: Adult passage of E in the judge context in 3 of 14 runs.

## Skipped

- 20261210-163330/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r1-20261210-163330: no merged literature
- 20261210-163330/bakeoff-openai_gpt-5.4-nano-20260317-dev-01-r2-20261210-163330: no merged literature
- 20261210-163330/bakeoff-z-ai_glm-5.2-20260616-dev-01-r1-20261210-163330: no merged literature
- 20261210-163330/bakeoff-z-ai_glm-5.2-20260616-dev-01-r2-20261210-163330: no merged literature
- e2e/20261209-110344: no merged literature
