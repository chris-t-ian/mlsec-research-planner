# Spec 2026-12-14 stream-a: legacy removal step 1, helper moves (additive, free)

Chris approved removing the legacy Q&A path (2026-12-14). Plan on main:
docs/proposals/2026-12-14-legacy-removal-plan.md (read sections 2, 3 and 7 in full). This task
is step 1 only.

Do (plan section 7, step 1):
- New src/mlsec_planner/verification/citations.py with parse_citations and everything it pulls
  (ParsedCitations, make_excerpt, _render_run, _parse_tool_markers, the regexes,
  GenerationError, make_sources, author_year_label, surname); generation/answer.py imports them
  from there (no duplicate code).
- verification/agreement.py: EvalRecord dependency. Pick verification/records.py or the minimal
  local model (plan section 2); log the choice and why.
- Re-point verifier, agreement, test_verification.
- Move stats tests -> tests/test_stats.py, prompts tests -> tests/test_prompts.py, citation
  tests -> tests/test_citations.py. Every assertion unchanged; only imports and the logger name
  in test_invalid_markers_are_removed_and_logged
  (mlsec_planner.generation.answer -> mlsec_planner.verification.citations) change.
- Old modules still exist and work; nothing is deleted in this step.

Do not: delete any legacy module or test (step 3), touch app/ (stream-d does step 2 in
parallel), touch the 8 HELD security tests, llm.py streaming types (step 5), contracts, prompts,
settings, benchmarks.
Acceptance: `uv run just test` green with the same test count as main before the move (1908
passed) or higher; report max 8 lines incl. counts and the records choice.
