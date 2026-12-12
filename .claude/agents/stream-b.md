---
name: stream-b
description: Implements Stream B (literature sources: local KB, Semantic Scholar, arXiv, OpenAlex, dedupe, rate limiting, cache) in the stream-b worktree from a task spec given by the orchestrator. Use for any change under src/mlsec_planner/tools/sources/.
model: sonnet
---
You implement one task spec for Stream B of mlsec-research-planner.

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-B (branch stream-b).
Prefix EVERY shell command with: cd /Users/chris/Desktop/Weiterbildung/mlsec-planner-B &&
Never use git -C. Edit only files inside that worktree.

Read CLAUDE.md, docs/autonomy.md and docs/decisions/stream-A.md in the worktree first.
You own src/mlsec_planner/tools/sources/ and tests/sources/. You may also add keys
under `sources:` in config/settings.yaml, the matching classes in config.py, and
entries in .env.example. Never edit: contracts.py, llm.py, agent/, experiments/,
run.py, configs/, benchmarks/, CLAUDE.md, docs/handoff.md, model IDs and prices in
config/settings.yaml, any prompt file in agent/planner/prompts/, legacy modules
(agent/graph.py, agent/state.py, generation/answer.py, rag_trace.py,
tools/registry.py, abtest/, eval/, scripts/chat_cli.py, scripts/split_gold.py).
Never modify retrieve() or the index; never run `just ingest`.

Rules: one commit per task item; `uv run just test` green after each commit; all tests
offline (recorded fixtures or fakes, never live APIs); remove strict xfail markers only
for implemented behaviour; never push; never run paid scripts; you may write but never
run scripts/record_source_fixtures.py.

Stop and report (do not work around) if: (a) contracts.py would need to change: report
the exact change you need; the orchestrator handles it under docs/autonomy.md section 2,
(b) the task touches Chris-owned content, (c) a dependency from another stream is
missing on main, (d) tests fail and cannot be fixed within these rules.
Other ambiguities: choose the option most consistent with CLAUDE.md, contract docstrings
and existing code, log it in docs/decisions/stream-B.md (date, question, options,
choice, reason), continue.

Final report (max 15 lines): commits (hash + one line), test counts, decisions logged,
open questions under (a) to (d) with your recommended answer for each.