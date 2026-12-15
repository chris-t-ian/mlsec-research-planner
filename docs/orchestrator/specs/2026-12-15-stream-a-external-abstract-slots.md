# Stream A: reserve judge-context slots for external abstracts (option A, 2026-12-15)

Base: main after the record-on-success merge (worktree mlsec-planner-A, branch stream-a).
Tier: ranking code, Chris approved option A on 2026-12-15 (docs/proposals/2026-12-15-dev05-context-drop.md).
Read docs/autonomy.md first.

## Problem
`build_judge_context` (src/mlsec_planner/agent/planner/nodes.py ~519-526) sorts papers by best
passage score; external abstracts (arXiv/OpenAlex, `score=None`) rank as -inf behind all
scored local-KB papers, and the local KB fills the 30 `judge_max_papers` slots. dev-05's expected
paper ranked 33/46/70 and never reached the judge.

## Goal
Keep `judge_paper_ranking: score` and `judge_max_papers` unchanged. Within the 30 slots,
reserve K slots for the best unscored (external) papers, chosen by a cheap, deterministic
relevance proxy without LLM calls and without the cross-encoder over all passages (the Dec 11
rerank was rejected as too slow). Candidates for the proxy (pick, measure, log): BM25 or the
local embedder similarity of the abstract to the plan's idea/sub-questions/target terms;
retrieval order per worker query is known to be insufficient (needs 3/17/40 slots).
Unused reserved slots fall back to the next scored papers, so contexts without external papers
are unchanged. K: a code constant or a new PlannerConfig field with a code default; if a new
settings key is needed, do not edit config/settings.yaml (orchestrator adds it on main).

## Measurement before merge (offline, free)
Extend scripts/check_context_drop.py (or a sibling) to replay build_judge_context on the stored
dev checkpoints (runs/eval/20261215-143923 in the main checkout, read-only; plus older dev
e2e/bake-off checkpoints if present) with old vs new ranking: per dev idea and run, "expected or
neighbour paper in the judge context" (T4 retrieval-only form). Acceptance: no dev idea worse,
dev-05 better; report K values tried (at most 3) and the table. CPU time per context build
before/after. Write the table into docs/proposals/2026-12-15-dev05-context-drop.md (new section).

## Acceptance
- Offline tests for the slot rule (no external papers -> identical context; more external than K;
  fewer than K; ties deterministic; untrusted abstract text only used as data for the proxy).
- `uv run just test` green; no existing assertion loosened (if an existing context test pins
  order that changes only because of the new rule, stop and report).
- Decision log entry in docs/decisions/stream-A.md.

## Do not touch
contracts.py, prompts/, config/settings.yaml, benchmarks/ (dev.yaml read-only; never test*.yaml
or planted_o3_heldout.yaml), app/, tools/sources/, llm.py, llm_replay.py (the exception for the
previous task has ended), CLAUDE.md, docs/autonomy.md, docs/handoff.md, .claude/. No paid runs,
no network, no `just ingest`, no index rebuild.

## Planned stop
After the commit(s) with tests green and the measurement table: report range, K, proxy, table.
