# Spec 2026-12-09 stream-a: judge context picks passages by relevance to the idea

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-A, branch stream-a.
Chris decision (2026-12-09): keep at most planner.judge_max_passages_per_paper (3) passages per
paper, but choose them by rerank score against the idea and its sub-questions instead of the
source-specific `Passage.score` (scores from different queries/sources are not comparable).
Evidence: docs/proposals/2026-12-09-e2e-dev01-dev03.md finding 1 (passage arxiv:2508.21146#34:0
mentions DCR, was retrieved, not selected).

## Behaviour
- `build_judge_context` gets an injected `PassageScorer` (protocol in agent/, in
  `JudgeContextDeps`): `score(queries: list[str], passages: list[Passage]) -> list[float]`.
- Queries = [idea text] + each sub-question's question text from the current plan. Passage
  relevance = max over queries of the reranker score. Per paper keep the top
  judge_max_passages_per_paper by relevance; ties by original order. Deterministic.
- Paper ranking and judge_max_papers: unchanged in this task (only passage choice per paper),
  unless the existing paper ranking uses the same non-comparable score; if so, STOP and report
  with a recommendation (that is a second tuning decision for Chris).
- Production scorer: the existing local cross-encoder reranker from `retrieval/` (local
  sentence-transformers, no LLM, no network), loaded once per run in wiring.py (not per call,
  not module-level). Text scored = the sanitized passage text already in the Passage.
- If the scorer raises, fall back to the current selection and log a warning (never fail the
  run for this).
- Emit via the EventSink: number of passages re-ranked, scorer used.

## Acceptance
- Unit tests with a fake scorer: the dev-01 shape (4 passages of one paper, the relevant one
  last by source score) -> relevant one selected; max-over-queries semantics; ties stable;
  scorer exception -> old behaviour + warning; papers set unchanged.
- One test (marked integration if it needs the real model files) that the production scorer
  loads with the configured reranker; default test run stays offline and fast.
- `uv run just test` green; no test weakened.
- Decision logged in docs/decisions/stream-A.md (D-number).

## Do not touch
contracts.py (quote_matches is Chris's: the `$` change is a separate contract proposal),
prompts, tools/sources/, experiments/, retrieval/ (reuse, do not modify; if a change is needed,
stop), benchmarks/, config/settings.yaml model IDs/prices, pyproject.toml/uv.lock.
No paid calls.

## Planned stop
One commit, green: final report (max 15 lines).

## Addendum: bake-off review lows (separate commit)
- scripts/run_bakeoff.py:379 cumulative stop: compare in integer micro-USD like the pre-check.
- run_bakeoff.py:320: close the infra if instrument_worker raises after build_graph_deps.
- summary.md: one-line note that cost is list price (no prompt-cache discount for anthropic/*).
