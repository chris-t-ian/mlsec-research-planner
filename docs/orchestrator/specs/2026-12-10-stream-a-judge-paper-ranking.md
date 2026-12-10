# Spec 2026-12-10 stream-a: judge paper ranking setting + offline replay (Chris decision, D25 follow-up)

Worktree mlsec-planner-A, after the overclaim_status migration is merged. Chris 2026-12-10 (verbatim):
"I take back my decision to wait for e2e evidence for ranking. Judge paper ranking (D25 follow-up):
evidence first, offline.
stream-a task: (1) setting planner.judge_paper_ranking: "score" | "rerank" (default "score");
"rerank" ranks papers by max PassageScorer relevance over all their passages, same scorer as D25.
(2) scripts/replay_judge_context.py: rebuild the judge context from stored runs/e2e/*.json
(literature papers + passages) with both modes, no LLM calls. Output per run: rank of each
expected_id and neighbor_id from benchmarks/novelty/dev.yaml under both modes, papers entering
and leaving the top judge_max_papers, scorer time. Run it on all existing e2e runs and write
the table to docs/proposals/. Do not change the default;"

## Goal
1. PlannerConfig `judge_paper_ranking: Literal["score","rerank"] = "score"`; settings.yaml
   `judge_paper_ranking: score  # Chris 2026-12-10` (config.py/settings.yaml approved for this key only).
   build_judge_context: "score" = current behaviour byte-identical; "rerank" = papers ordered by
   max PassageScorer relevance over all their passages (query set = D25: [idea] + sub-questions),
   ties by current order; passage selection per paper unchanged (D25). Scorer runs once per passage
   (reuse D25 scores, no double scoring).
2. scripts/replay_judge_context.py: reads runs/e2e/*.json (read-only), rebuilds the judge context
   with both modes using the real local reranker, no LLM/network calls (assert/guard: no API key
   needed). Idea id -> benchmarks/novelty/dev.yaml expected_ids / neighbor_ids (read-only).
   Per run: run file, idea id, rank (or "not retrieved" / "retrieved, outside top N") of each
   expected and neighbor id in both modes, papers entering/leaving top judge_max_papers, scorer
   wall time. Runs whose JSON lacks papers/passages (e.g. failed run 3) are listed as skipped with
   the reason. Output Markdown to stdout or --out.
3. Run it on all 5 runs/e2e/*.json and write docs/proposals/2026-12-10-judge-paper-ranking-replay.md
   (the table + 3-line reading, no recommendation beyond the data). Do not change the default.

Acceptance: `uv run just test` green (or pytest green if main lint is still red; say so), offline;
unit tests for both modes (rerank order, ties, "score" unchanged) and for the script on a tiny
fixture JSON with a fake scorer. Do not touch contracts.py, prompts, benchmarks/, runs/ (read
only), tools/sources, experiments. No paid calls, no ingest/index rebuild. One or two commits,
D-number, report <= 10 lines with the headline numbers.

## Addendum (orchestrator, D41 review lows) - separate commit
- wiring.check_critic_provider: compare prefixes case-insensitively; tests for no-"/" and case.
- run_bakeoff.py: pre-check each worker candidate against models.critic's provider before any run;
  a clashing candidate is reported once as "skipped: same provider as critic" (no paid call), not
  N failed runs.
- record_source_fixtures.py: test main() exit code 2 + friendly output for a named disabled source;
  create --out only after the source check.
