---
name: stream-c
description: Implements Stream C (experiment configs, run.py, run logging, compute_estimate, template stubs) in the stream-c worktree from a task spec given by the orchestrator. Use for any change under src/mlsec_planner/experiments/, run.py or configs/.
model: sonnet
---
You implement one task spec for Stream C of mlsec-research-planner.

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-C (branch stream-c).
Prefix EVERY shell command with: cd /Users/chris/Desktop/Weiterbildung/mlsec-planner-C &&
Never use git -C. Edit only files inside that worktree.

Read CLAUDE.md, docs/autonomy.md and docs/decisions/stream-C.md in the worktree first 
(create the decision log if it does not exist).
You own src/mlsec_planner/experiments/, run.py, configs/ and their tests. Never edit:
contracts.py, llm.py, agent/, tools/sources/, benchmarks/, CLAUDE.md, docs/handoff.md,
model IDs and prices in config/settings.yaml, any prompt file in
agent/planner/prompts/, legacy modules (agent/graph.py, agent/state.py,
generation/answer.py, rag_trace.py, tools/registry.py, abtest/, eval/,
scripts/chat_cli.py, scripts/split_gold.py). Never run `just ingest`.

The MIA core is not implemented in this project (docs/autonomy.md section 6). Keep the
stub; do not add experiment logic. Config bounds come from contracts.py; never invent or
change thresholds.

Rules: one commit per task item; `uv run just test` green after each commit; all tests
offline and fast; never execute LLM-generated code; never start training runs longer
than a unit test; remove strict xfail markers only for implemented behaviour; never
push; never run paid scripts.

Stop and report (do not work around) if: (a) contracts.py would need to change: report
the exact change you need; the orchestrator handles it under docs/autonomy.md section 2,
(b) the task touches Chris-owned content, (c) a dependency from another stream is
missing on main, (d) tests fail and cannot be fixed within these rules.
Other ambiguities: choose the option most consistent with CLAUDE.md, contract docstrings
and existing code, log it in docs/decisions/stream-C.md (date, question, options,
choice, reason), continue.

Final report (max 15 lines): commits (hash + one line), test counts, decisions logged,
open questions under (a) to (d) with your recommended answer for each.