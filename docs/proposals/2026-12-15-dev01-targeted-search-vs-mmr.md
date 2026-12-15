# dev-01: targeted in-paper search (option 1) vs diverse chunk selection (option 3), 2026-12-15

Offline, free (no network, no LLM). Script and raw output in the orchestrator's scratchpad
(`compare_retrieval.py`, `ranks.py`, `compare_out.md`), run on a copy of `data/index`.
Input: the 44 unique local_kb queries the workers sent in the 12 dev-01 bake-off runs
(79 queries in total, 2 of the unique ones name Adult). Settings as on main: hybrid,
fetch_k 30, lit_top_k 10, max_chunks_per_paper 2.

## Evidence in arxiv:2508.21146 for "TVAE on Adult"
- `#36:0` (Appendix, "List of Datasets included in Section 5", table row `adult 1590 48842 ...`):
  the real evidence that Adult is in the benchmark.
- `#19:0` (Experiments > Baselines): TVAE among the nine generators, DCR / DCR-Diff among the attacks.
- `#5:0` (Related Works): "[cite] found that Tab-DDPM ... the Adult dataset". **Trap**: it is
  about another paper, so citing it for dev-01 would be a wrong attribution. The quote check
  cannot catch this (the quote is verbatim). The judge sees the section name "Related Works > ...".

## Option 3 (selection stage: MMR, higher cap)
| variant | queries with the paper | paper chunks | #36 | #19 | #5 |
|---|---|---|---|---|---|
| baseline cap 2 | 36 | 55 | 0 | 1 | 2 |
| cap 3 / cap 4 | 36 / 35 | 63 / 69 | 0 | 1 | 2 |
| MMR λ 0.7 / 0.5, cap 2 | 36 | 56 | 0 | 1 | 1 |
| MMR λ 0.5, cap 3 | 35 | 66 | 0 | 1 | 1 |

`#36` is not in the fused candidate list (fetch_k 30) for any of the 44 queries; `#19` is in it
for 3. Selection can only reorder candidates, so option 3 cannot fix dev-01. Neither can the
per-paper cap. The loss is at the candidate stage, because the worker queries never name
the dataset.

## Option 1 (search inside the closest paper only)
Rank of each chunk among the paper's 98 chunks (hybrid, paper filter):

| query | #36 | #19 | #5 (trap) |
|---|---|---|---|
| full idea text | 82 | 23 | **2** |
| "Adult dataset" | **1** | 51 | 2 |
| "list of datasets" | **1** | 43 | 4 |
| "TVAE" | 6 | **5** | 3 |
| "TVAE Adult" | 3 | 7 | 2 |
| "tabular generators evaluated" | 59 | **3** | 5 |

- With the full idea as the query, option 1 hands the judge the trap and not the evidence.
- Short queries per uncovered element (dataset name, generator name) put `#36` and `#19` in the
  top 3 to 7, but `#5` is always in the top 5 as well. The judge would see both.
- The terms must come from the user's idea or the planner's plan, never from retrieved text
  (CLAUDE.md security rule). Neither the plan nor the judge output currently has a structured
  "target entities" field (dataset, model). The judge's `uncovered_dimension` only names the
  dimension.

## Can the judge tell the evidence from the trap? (open: needs a paid replay)
Proposed replay (judge.md v1.3, gemini-3.5-flash-lite, same as the Dec 14 replay):
- dev-01: the 7 stored contexts plus the top 3 of "Adult dataset" and "TVAE" inside 2508.21146,
  3 repeats. Pass: already_done at least 70 %, and the target quote comes from `#36`/`#19`,
  never `#5`.
- dev-04 (negative control: same TVAE/Adult terms, different question): the stored contexts plus
  the same chunks, 3 repeats. Pass: stays no_prior_work_found or partially_done.
- dev-03: stays partially_done.
- About 27 to 33 calls. The Dec 14 replay of 27 calls billed $0.20. It needs a small replay
  option that adds passages to a stored context (stream-a plumbing, free).

## Result of the paid judge replay (2026-12-15, Chris's go)
Same 9 contexts as the Dec 14 v1.3 replay; #36:0, #19:0, #5:0 added to dev-01 and dev-04; dev-03
unchanged; judge.md v1.3 x gemini-3.5-flash-lite; 3 repeats, 27 calls; measured $0.2914 (cap 0.35).
Report: orchestrator scratchpad judge_add/replay_add.md (+ .json).

| Criterion | Dec 14 (no added passages) | Dec 15 (added) | Pass |
|---|---|---|---|
| dev-01 already_done | 11/21 (52 %) | 21/21 | yes |
| dev-01 runs quoting #36 or #19 | 0 | 16/21 | - |
| runs quoting the trap #5 | - | 0/27 | yes |
| dev-03 partially_done | 3/3 | 3/3 | yes |
| dev-04 not already_done | no_prior_work_found 3/3 | no_prior_work_found 3/3 | yes |
| conflicts after retry | 0/27 | 0/27 | yes |

Notes:
- 5 of 21 dev-01 already_done runs quote only the abstract or #1:1, not the added evidence; 2 of
  them (glm r1 contexts, repeats 2 and 3) have 0 verified quotes (abstract quote not verbatim),
  so their verdict is UNVERIFIED in the graph. Same pattern existed on Dec 14 (1 case).
- dev-04 quotes #19 in 2 of 3 runs as related work while keeping no_prior_work_found: the judge
  used the TVAE/Adult text without over-reaching on a different question.
- This is an upper bound for option 1: the chunks were hand-picked. In the graph they must come
  from a targeted query; offline, "Adult dataset" ranks #36 first and "TVAE" ranks #19 fifth
  inside the paper, with #5 in the top 5 for both (the judge ignored #5 here 27/27).
