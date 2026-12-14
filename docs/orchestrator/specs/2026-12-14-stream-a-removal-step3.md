# Spec 2026-12-14 stream-a: legacy removal step 3, delete the Q&A core (free)

Chris approved the removal; Q1 answered and its replacements are merged (92b02c9). Plan:
docs/proposals/2026-12-14-legacy-removal-plan.md sections 1, 3, 7 (step 3); HELD mapping in
docs/decisions/stream-A.md (replaced: 2, 5, 6, 8; not replaced by Chris's decision: 1 injection
block on ideas, 3, 4, 7 canary).

Do (plan step 3): re-point agent/graph.py-free imports first where the reviewer noted re-exports
(agent/graph.py:74 and abtest/runner.py:45 import helpers via generation.answer; they are deleted
anyway); delete agent/graph.py, agent/state.py, generation/answer.py, rag_trace.py,
tools/registry.py, abtest/* except stats.py, eval/* Q&A scripts and gold data (keep results/),
scripts/chat_cli.py, scripts/split_gold.py and the other plan-listed scripts, the plan-listed test
files and tests (incl. the 8 HELD tests, now allowed); edit agent/__init__, tools/__init__,
justfile recipes, test_hardening, test_persistence, test_legacy_isolation per plan; re-point the
corpus tests of test_injection_e2e to LocalKBSource as the plan says.
Q5 (Chris not asked yet): test_legacy_isolation's first test: do NOT replace or delete it beyond
what the plan marks as edit; if it cannot stay meaningful, stop rule (b) and report.
Do not: app/ (stream-d works in parallel), contracts, prompts, settings, pyproject (orchestrator
does step 4: README, cleanup-proposal, matplotlib, unused settings keys), llm.py streaming types
(step 5).
Acceptance: `uv run just test` green; report max 10 lines: files deleted, tests deleted (count vs
plan's 118 incl. 8 held), tests re-pointed, anything left for step 4/5.
