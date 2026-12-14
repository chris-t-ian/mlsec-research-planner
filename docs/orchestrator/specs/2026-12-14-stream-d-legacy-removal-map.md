# Spec 2026-12-14 stream-d: map the legacy Q&A removal (free, read-only analysis + proposal)

Chris approved removing the legacy Q&A path (2026-12-14). Step 1 is this map; step 2 (the
removal itself, split stream-a core / stream-d app, one reviewed merge) follows from it.

Input: docs/cleanup-proposal.md (rows marked replace-later / drop for the Q&A path).
Candidates: src/mlsec_planner/agent/graph.py, agent/state.py, agent/__init__.py re-exports,
generation/answer.py, rag_trace.py, tools/registry.py, abtest/ (keep stats.py), eval/ Q&A
scripts and gold Q&A data (keep results/), scripts/chat_cli.py, scripts/split_gold.py,
scripts/ask*.py if Q&A-only, app/main.py legacy profile, app/render.py Q&A rendering, justfile
recipes, README sections.
Keep: spotlighting (generation/prompts.py), security/*, retrieval/*, ingest/*, verification/
(claim verification), llm.py, startup.py, auth.py, config.py.

## Deliverable: docs/proposals/2026-12-14-legacy-removal-plan.md
1. Per file: delete / keep / move-helper / edit, with owner stream (A core incl. tests outside
   tests/app, D app + tests/app) and the reason. Use static import analysis (AST over src/,
   app/, scripts/, eval/, tests/), not guesses.
2. Helpers a kept module imports from a removed one (known: verification/verifier.py imports
   parse_citations and GenerationError from generation/answer.py; app/render.py uses answer and
   rag_trace helpers): where each moves.
3. Tests: every test file that imports a removed module. Per test: delete with its module
   (tests only that module's behaviour) or re-point (it protects a kept guarantee, e.g.
   injection / canary / output filter / hardening tests running through the Q&A graph). For each
   re-point: which planner-path test covers the same guarantee today, or what new test is
   needed. CLAUDE.md: never delete a test to make a change pass; a security guarantee that would
   lose its only test is listed as an open question for Chris, not dropped.
4. Dependencies that become unused (pyproject.toml is shared, main only): list only.
5. tests/test_architecture.py stays intact; note anything it references.
6. Planner profile becomes the only and default Chainlit profile: what changes in app/main.py.
7. Order of operations so main is never half-removed, and an estimate per part.

## Rules
Read-only: do not delete or edit code in this task; only write the proposal and your decision
log entry. Do not open benchmarks/novelty/test*.yaml, .env. Commit on stream-d only.
Acceptance: proposal committed; report max 10 lines (counts: files deleted / moved / edited,
tests deleted / re-pointed, open questions for Chris).
