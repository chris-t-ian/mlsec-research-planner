# Spec 2026-12-14 stream-a: offline check of the saturation rule (DRAFT, waits for Chris's go)

Source: handoff section 10 ("Retrieval and judge context"): hypothesis that the saturation rule
(another round only if the last round added >= planner.saturation_min_new_papers = 3 new unique
papers) never triggers, because arXiv/OpenAlex return ~10 papers per query, so every run does 3
rounds and floods the pool (dev-03 run 173851: expected papers ranked 56+ in a pool of 158).
Fix idea to evaluate: count only new papers that enter the top `planner.judge_max_papers` of the
judge ranking.

This is analysis only. Changing the rule or the parameter is tuning (docs/autonomy.md section 3,
not active): the result goes into a proposal, not into code or settings.yaml.

## Goal
For every stored run with a judge context (runs/bakeoff/**, runs/e2e/** checkpoints, dev ideas
only), per pivot and literature round r:
1. papers in the pool after round r, new papers in round r under today's rule (merge_node logic,
   reuse it, do not re-implement the dedupe);
2. new papers in round r that enter the top judge_max_papers (30) of the `score` ranking built
   from the pool after round r (reuse build_judge_context / the ranking code, score mode only;
   no rerank, no network, no LLM);
3. rank of the expected and neighbour papers (benchmarks/novelty/dev.yaml only) in the score
   ranking after each round, and whether they are inside the top 30;
4. stop round under today's rule and under the alternative rule for thresholds 1 to 5.

Output: `docs/proposals/2026-12-14-saturation-offline-check.md` with one table per idea and a
summary: how often today's rule triggered; for each alternative threshold, rounds saved and
whether any run loses an expected/neighbour paper from the top 30 (or gains one).

## Files
- New: `scripts/check_saturation.py` (read-only on checkpoints, opens sqlite read-only like
  replay_judge.py), `tests/planner/test_check_saturation_script.py` (fake checkpoints, offline).
- Do not touch: contracts.py, config/settings.yaml, prompts, agent/ node logic (reuse only),
  benchmarks/ (read dev.yaml only; never read or open test*.yaml), tools/sources/, app/.

## Acceptance
- No network, no LLM call, no API key read; `--dry-run` not needed (free).
- Deterministic: same checkpoints give byte-identical tables.
- Run on all stored dev runs with a judge context; report wall time.
- `uv run just test` green. Decisions in docs/decisions/stream-A.md.

## Planned stop
After the proposal file and the commits. Report: commits, test counts, the summary table, open
questions. No settings change.
