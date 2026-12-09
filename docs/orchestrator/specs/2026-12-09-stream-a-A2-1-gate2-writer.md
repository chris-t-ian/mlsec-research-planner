# Spec 2026-12-09 stream-a: A2.1 Gate 2, routing after critic/gate2, Markdown writer

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-A, branch stream-a, at main.
A2 is split. This task contains only the parts with no Chris-owned content. Designer prompt,
critic severities/thresholds and the saturation criterion are waiting for Chris (A2.2 to A2.4).

## Part 1: Gate 2 + routing (one commit)
- `gate2_node` (nodes.py:632) as documented: `interrupt()` with a `Gate2Request` (assessment,
  design, critic, revisions_left = MAX_REVISIONS - revisions), resume with a `Gate2Decision`.
  "revise" increments `revisions` (never above MAX_REVISIONS; with 0 left, a revise is rejected by
  re-interrupting with an error, mirroring Gate 1's invalid-resume handling, if Gate2Request
  has no error field, STOP and report: that would be a contract change). "stop" sets
  STOPPED_BY_USER. Invalid resume values (including None) are handled like Gate 1.
- `after_critic` and `after_gate2` (routing.py) as documented in their docstrings.
- Graph: do NOT route after_judge to the designer yet (designer is A2.3). Gate 2 and both
  routers are unit-tested in isolation and in a small subgraph test with fake designer/critic
  nodes, using the SQLite checkpointer and LANGGRAPH_STRICT_MSGPACK=true like Gate 1's tests.
- Remove strict xfail markers only for what is implemented.

## Part 2: Markdown writer (one commit)
- Pure function `render_report_markdown(report: ResearchReport) -> str` in agent/planner/
  (no LLM). Sections: idea, final plan (sub-questions, topic), verdict label exactly as
  `NoveltyAssessment.label` (never reworded, never the word "novel" outside quotes), confidence,
  closest work with overlap/difference and each quote with its passage_id and MATCH/NO MATCH,
  gaps, failed sources, design (if any: rationale, config as YAML block, compute estimate),
  critic findings, cost and call count, warnings. Untrusted text (titles, quotes) is escaped
  for Markdown (no raw HTML, no link injection: escape `[`, `]`, `<`, `>`, backticks), test it.
- `writer_node` stores the Markdown in the report flow without a contract change (if the
  contract has no field for it, return it in state only if PlannerState allows; otherwise the
  e2e script renders it from the report). Do not change contracts.py.
- `scripts/run_planner_e2e.py` writes `runs/e2e/<timestamp>.md` next to the JSON.
- Golden test with a fixture report (verdict, 2 closest works, 1 failed quote, 1 failed source,
  no design) and one with a design; plus "novel" never appears outside quotes.

## Part 3: review lows from eb8430c (one commit)
- nodes.py:456: expose scorer failure in step_finished metadata (`passage_scorer_failed: true`).
- wiring.py:76: if retrieval exists and its reranker is deliberately off (None), do not build a
  CrossEncoder; use no scorer (old selection) and log it.
- D25 wording ("same commit" -> separate commit 83d6bec); remove dead `queries_for`; fix the
  nodes.py:428 docstring.

## Acceptance
`uv run just test` green after each commit; no test weakened; offline tests; decisions logged
(D-numbers) in docs/decisions/stream-A.md.

## Do not touch
contracts.py, prompts (no new prompt files either), tools/sources/, experiments/, retrieval/,
benchmarks/, CLAUDE.md, docs/handoff.md, settings.yaml model IDs/prices, pyproject.toml/uv.lock.
No paid calls; do not run the e2e script.

## Planned stop
After the three commits: final report (max 15 lines).
