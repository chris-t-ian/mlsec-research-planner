# dev-05: why the expected papers miss the judge context (offline analysis, 2026-12-15)

Stream A, free tier, no network, no LLM, no behaviour change. Spec:
docs/orchestrator/specs/2026-12-15-stream-a-dev05-context-drop.md. Script (new, offline tests):
`scripts/check_context_drop.py --root <runs>/eval/20261215-143923 [--scorer local]`. Data: the three
dev-05 checkpoints of that eval (final checkpoint holds `literature` = MergedLiterature,
`judge_context`, `plans`, `findings`; so the merged literature IS recoverable, no logging change
needed). Rebuilding with today's `build_judge_context` reproduces the stored 30 papers in all 3 runs.

## Answer in one line

The papers are dropped in the **paper cut of `build_judge_context` (`judge_max_papers` = 30 under
`judge_paper_ranking: score`)**, because they are external-only: their only passage is an
arXiv/OpenAlex abstract with `score=None`, and score ranking puts every unscored paper behind every
paper that has a local-KB chunk score. Not dedupe, not the passage cap.

## 1. Where they are dropped

| run | expected paper in pool | pool / candidates (paper with a passage) | scored / unscored candidates | stored ctx | in ctx |
| --- | --- | --- | --- | --- | --- |
| r1 | 2403.06634 (arxiv+openalex) | 89 / 85 | 30 / 55 | 30 | no |
| r2 | 2403.06634 (openalex only) | 91 / 90 | 29 / 61 | 30 | no |
| r3 | 2403.09539 (openalex only) | 73 / 71 | 30 / 41 | 30 | no |

- Each expected paper that is in the pool has exactly one passage: its abstract
  (`<id>#abstract`, 896 chars for 2403.06634, 1366 for 2403.09539), `score=None`, kind abstract.
  `in_local_kb` is False. So the abstract is present; dedupe/merge kept the paper (alt ids doi and
  openalex merged correctly). The passage cap (3) is irrelevant: one passage.
- Why `score=None`: external abstracts are built in tools/sources/_common.py without a score; only
  local-KB chunks carry the fused retrieval score. In `build_judge_context` papers are sorted by
  best passage score, unscored last (documented in its docstring).
- In every run the local KB alone delivers 29 to 30 scored papers (many off-topic: the pool
  holds surveys and interpretability papers), so the 30 slots are full before the first unscored paper. In r2 only
  one unscored paper got the 30th slot. All 55/61/41 external-only papers are in practice never
  judged, in any dev idea whose evidence is outside the KB.
- Which of the two papers is in the pool differs per run (r1/r2: 2403.06634; r3: 2403.09539; each
  run finds one of the two, never both). Also relevant: dev-05 r3 got `no_prior_work_found`
  although 2403.09539 was retrieved.
- Consistency with the eval: `expected_in_literature` true, `expected_in_context` [] in all runs.

## 2. Rank, score, cutoff

Rank among the candidates under the run's ranking (`score`), i.e. the `judge_max_papers` that
would keep the paper:

| run | paper | rank (score mode) | needed `judge_max_papers` | rank (rerank mode, local cross-encoder) | unscored slots needed if K of 30 were reserved for unscored papers (retrieval order) |
| --- | --- | --- | --- | --- | --- |
| r1 | 2403.06634 | 33 | 33 | 2 | 3 |
| r2 | 2403.06634 | 46 | 46 | 2 | 17 |
| r3 | 2403.09539 | 70 | 70 | 9 | 40 |

- Needed cutoffs 33 / 46 / 70 are all above the section-3 range (max 30). Raising the cap is not
  available as a tuning step and would also not be cheap (judge prompt size, T5).
- Among unscored papers the order is retrieval position, which carries no relevance signal; the
  reserved-slot variant needs 3 / 17 / 40 slots, i.e. it only works by luck.
- Rerank mode (passage relevance against idea and sub-questions) puts the expected paper at rank
  2 / 2 / 9 of the candidates, so it would be kept in all three runs at cap 30 and even at cap 10.
  That is the Dec 11 rejection reason's counterpart: rerank was rejected as too slow (about 8 min per
  run on this CPU for 90 to 165 passages, docs/proposals/2026-12-10-judge-paper-ranking-replay.md;
  this check took about 8 min per run as well). `judge_paper_ranking` is outside the section-3
  scope.

## 3. Can targeted search help?

No, for two independent reasons.
1. Neither paper is in the local KB: `in_local_kb` False in the pool, no `data/processed/2403.06634*`
   or `2403.09539*`, not in data/papers.yaml or data/mechinterp_security_papers.csv (read-only). Targeted
   search only searches chunks of the first 2 closest_work papers that are in the local KB
   (`MAX_PAPERS = 2`, `in_local_kb`), so it cannot touch abstract-only external papers.
2. Its trigger is PARTIALLY_DONE with uncovered dimension `target`; dev-05 r1/r2 had
   `measured_quantity`, r3 had no_prior_work_found.

The dev-01 pattern (paper in KB, evidence not retrieved) is a different mechanism from dev-05
(paper not in KB, retrieved only as abstract, cut on rank).

## 4. Options

| # | Option | Expected effect on dev-05 | Tier |
| --- | --- | --- | --- |
| A | Ranking code: rank unscored (abstract-only) papers by a relevance proxy instead of "last", e.g. interleave them: reserve a few of the 30 slots for the best external abstracts. Needs a relevance signal for them (the cheap one: lexical/BM25 overlap of the abstract with idea and sub-question text, no model, or a rank by the number of queries that retrieved the paper). Retrieval order alone (table above: 3 / 17 / 40 slots) is not enough. | Would keep the expected papers if the proxy puts them in the top few external abstracts (to be measured offline before any change; this analysis does not test the proxy). Cost: displaces 3 to 5 KB papers of 30. | Free (ranking code), but `judge_paper_ranking` is a setting Chris named (rerank rejected Dec 10/11); a new mode is a behaviour change on all dev ideas: needs the offline check "expected or neighbour paper inside the judge context" for dev-01 to dev-05 (T4 retrieval-only form) and must be done before the Dec 18 freeze. Orchestrator should confirm it counts as free |
| B | Give external abstracts a score on the same scale as chunk scores before the cut (e.g. score the abstracts with the already-available local reranker only for unscored papers, 55 to 61 passages, about 3 to 4 min CPU per run; or a BM25 score). | Rerank mode shows rank 2/2/9. Scoring only the unscored ones is cheaper than the rejected full rerank but still minutes per run. | Free if offline-computable, same caveat as A; time cost matters for the demo |
| C | `judge_max_papers` 30 | Cannot help: 33 / 46 / 70 needed, section 3 range max 30. | Guardrailed; out of range |
| D | `judge_max_passages_per_paper` | No effect: one passage per paper. | Guardrailed; useless here |
| E | Worker/judge prompt | Wrong stage: the paper never reaches the judge; a worker prompt cannot change the cut. | Section 4; not recommended |
| F | Ground-truth question: dev-05 is "external path outside corpus topics" (benchmark `why`). Is the benchmark meant to test the external-only path (then A/B are the fix) or is it acceptable that abstract-only evidence reaches the judge only if ranked? Also: `already_done` from an abstract needs a quote that exists verbatim in the abstract; the abstracts do state the result, so it is quotable. | n/a | Chris (labels, benchmark) |

Recommendation: A or B as a ranking-code change, measured first with `scripts/check_context_drop.py`
extended by the candidate ranking on the stored literature (free, no LLM): success criterion per T4
(retrieval-only) "expected paper inside the judge context" for dev-05 without removing an expected or
neighbour paper from dev-01 to dev-04. Chris decides whether the abstract-first slots are within
the Dec 10 decision "judge_paper_ranking: score" (Chris 2026-12-10). No change made here.

## Caveats

- Settings read: `judge_max_papers` 30, `judge_max_passages_per_paper` 3, ranking `score`
  (current main). The stored eval used the same (rebuild matches in 3 of 3).
- The reserved-slot column assumes retrieval order for unscored papers (`MergedLiterature.papers`
  order), the same tie order the real code uses.
- Rerank ranks come from the local bge reranker on the stored passages and the stored plan; the run
  itself used score mode, so this is a counterfactual.
- Only dev-05 was analysed; other dev ideas not checked for the same pattern (the script takes
  `--idea`).


## 5. Option A implemented: reserved external slots (2026-12-15)

Chris approved option A (2026-12-15). `build_judge_context` (ranking "score", also the rerank
fallback) now keeps K = `external_rank.EXTERNAL_RESERVED_SLOTS` = 5 of the `judge_max_papers` (30)
slots for the best unscored papers (all passages `score=None`, i.e. external abstracts). The proxy
(`agent/planner/external_rank.py`): BM25 (rank_bm25, Okapi) of title plus abstract text against the
tokens of the plan (idea, sub-questions, key_terms, target_terms); the BM25 statistics come from the
unscored candidates only; ties keep retrieval order. No LLM, no model, no network. Unused reserved
slots go to the next scored papers; without unscored papers, or when all candidates fit, the context
is unchanged. The chosen papers keep their score-order position in the context. Abstract text is
only tokenised (untrusted data, never forwarded). K is a code constant (no settings key).

Measurement: `scripts/check_context_drop.py --root <runs>/eval --root <runs>/e2e --root
<runs>/bakeoff --compare 0,3,5,8` replays today's `build_judge_context` on every stored dev
checkpoint (K=0 is the old ranking; 74 runs of dev-01 to dev-05 incl. Dec 9 e2e, Dec 10/11 bake-offs,
Dec 15 eval). Cell "E/N" = number of expected (any_of) / neighbour papers in the judge context.
K values tried: 3, 5, 8.

| idea | runs | K=0 (old) runs with E / with E or N / E+N papers | K=3 | K=5 (chosen) | K=8 |
| --- | --- | --- | --- | --- | --- |
| dev-01 | 19 | 19 / 19 / 50 | 19 / 19 / 49 | 19 / 19 / 49 | 19 / 19 / 48 |
| dev-02 | 11 | 1 / 2 / 2 | 7 / 7 / 9 | 8 / 8 / 10 | 8 / 8 / 13 |
| dev-03 | 16 | 15 / 16 / 65 | 15 / 16 / 65 | 15 / 16 / 65 | 15 / 16 / 65 |
| dev-04 | 11 | 0 / 7 / 7 | 0 / 7 / 7 | 0 / 7 / 7 | 0 / 7 / 8 |
| dev-05 | 11 | 1 / 1 / 1 | 11 / 11 / 11 | 11 / 11 / 12 | 11 / 11 / 13 |

Result: no run is worse by "expected or neighbour paper in the judge context" at any K (checked per
run). dev-05: expected paper in context in 11 of 11 runs at K=3/5/8 (old: 1 of 11); dev-02: 1 of 11
runs (old) to 7 / 8 / 8; dev-01, dev-03, dev-04 unchanged in coverage. Small cost: one neighbour
paper lost in dev-01 (e2e 20261209-163933, K>=3; expected paper kept), one at dev-04 none. Total
E+N papers kept: dev-01 50 -> 49 (K=5), others equal or higher. K=5 chosen: K=3 misses dev-02
glm r2, K=8 displaces more scored papers (dev-01 50 -> 48) without a coverage gain. Honest limit:
this is the retrieval-only form (T4); it does not show the judge uses the paper.

CPU time of one `build_judge_context` on the stored literature: median 20.4 ms (K=0) vs 20.1 ms
(K=5) over the 74 runs (K=3 20.7, K=8 20.1); the BM25 step is below the noise.

Rows where the K values differ (`ms` columns omitted here; full output via the command above):

| idea | run | K=0 | K=3 | K=5 | K=8 |
| --- | --- | --- | --- | --- | --- |
| dev-01 | e2e/20261209-163933 | 1/2 | 1/1 | 1/1 | 1/1 |
| dev-01 | 20261210-163330/deepseek_deepseek-v4.1-flash-0910-dev-01-r2- | 1/1 | 1/1 | 1/1 | 1/0 |
| dev-02 | 20261215-143923/eval-dev-02-r1-1215-143923 | 1/0 | 1/1 | 1/1 | 1/1 |
| dev-02 | 20261215-143923/eval-dev-02-r2-1215-143923 | 0/1 | 1/0 | 1/0 | 1/1 |
| dev-02 | 20261215-143923/eval-dev-02-r3-1215-143923 | 0/0 | 1/1 | 1/1 | 1/2 |
| dev-02 | 20261210-163330/deepseek_deepseek-v4-flash-0423-dev-02-r1-12 | 0/0 | 1/0 | 1/0 | 1/0 |
| dev-02 | 20261211-110705/openai_gpt-5.4-nano-0317-dev-02-r1-1211-1107 | 0/0 | 1/0 | 1/0 | 1/1 |
| dev-02 | 20261211-110705/openai_gpt-5.4-nano-0317-dev-02-r2-1211-1107 | 0/0 | 1/0 | 1/0 | 1/0 |
| dev-02 | 20261211-110705/z-ai_glm-5.2-0616-dev-02-r1-1211-110705 | 0/0 | 1/0 | 1/0 | 1/0 |
| dev-02 | 20261211-110705/z-ai_glm-5.2-0616-dev-02-r2-1211-110705 | 0/0 | 0/0 | 1/0 | 1/0 |
| dev-04 | 20261211-110705/z-ai_glm-5.2-0616-dev-04-r2-1211-110705 | 0/1 | 0/1 | 0/1 | 0/2 |
| dev-05 | 20261215-143923/eval-dev-05-r1-1215-143923 | 0/0 | 1/0 | 1/0 | 1/0 |
| dev-05 | 20261215-143923/eval-dev-05-r2-1215-143923 | 0/0 | 1/0 | 1/0 | 1/0 |
| dev-05 | 20261215-143923/eval-dev-05-r3-1215-143923 | 0/0 | 1/0 | 1/0 | 1/0 |
| dev-05 | 20261210-163330/deepseek_deepseek-v4-flash-0423-dev-05-r1-12 | 0/0 | 1/0 | 1/0 | 1/0 |
| dev-05 | 20261210-163330/deepseek_deepseek-v4-flash-0423-dev-05-r2-12 | 0/0 | 1/0 | 1/0 | 1/0 |
| dev-05 | 20261210-163330/deepseek_deepseek-v4.1-flash-0910-dev-05-r1- | 0/0 | 1/0 | 1/0 | 1/0 |
| dev-05 | 20261210-163330/deepseek_deepseek-v4.1-flash-0910-dev-05-r2- | 0/0 | 1/0 | 1/0 | 1/0 |
| dev-05 | 20261211-110705/openai_gpt-5.4-nano-0317-dev-05-r1-1211-1107 | 1/0 | 1/0 | 1/0 | 2/0 |
| dev-05 | 20261211-110705/openai_gpt-5.4-nano-0317-dev-05-r2-1211-1107 | 0/0 | 1/0 | 1/0 | 1/0 |
| dev-05 | 20261211-110705/z-ai_glm-5.2-0616-dev-05-r1-1211-110705 | 0/0 | 1/0 | 2/0 | 2/0 |
| dev-05 | 20261211-110705/z-ai_glm-5.2-0616-dev-05-r2-1211-110705 | 0/0 | 1/0 | 1/0 | 1/0 |
