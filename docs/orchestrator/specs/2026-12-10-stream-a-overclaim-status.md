# Spec 2026-12-10 stream-a: migrate O3 to contracts 1.0.3 overclaim_status + D39 review fix

Worktree mlsec-planner-A, rebased onto main (2ef9791 = D39 on top of 3557f36, contracts 1.0.3 5fb679d).
Main is red: 15 tests in test_critic_overclaim.py / test_report_markdown.py fail because
CriticReport (1.0.3) rejects origin "llm" findings unless overclaim_status == "ok", and the D36
marker finding has origin "llm". Separately ruff E501 at contracts.py:11 (Chris fixes; do not touch).

## Goal
1. critic_node sets CriticReport.overclaim_status: "ok" when O3 ran (findings possibly empty),
   "failed" (parse/HTTP failure after retry, tokenizer failure), "skipped_budget", "disabled"
   (not run). Delete the D36 marker finding and overclaim.is_marker.
2. Gate 2 step_started `warnings` and ResearchReport.warnings derive from overclaim_status:
   "failed" -> "overclaiming check failed", "skipped_budget" -> "overclaiming check skipped (budget)".
   Markdown report: the status shown once (Warnings section and/or a critic status line; decide, log).
3. Revision loop: each critic pass sets its own status (new CriticReport per revision).
4. D39 review fix: test that the stems of PROMPTS_DIR/*.md equal
   set(SYSTEM_PROMPTS) | PROMPT_PLACEHOLDERS.keys() (prompt_check.py), so a new prompt cannot skip
   validation.
5. Update D36 with a note "superseded by contracts 1.0.3" and log the migration as D40.

Acceptance: pytest green (run `uv run pytest` directly; `just test` stops at the contracts.py E501
until Chris fixes it, report that), ruff clean on your files, offline, no test weakened (tests that
asserted the marker change because Chris's contract removes it; name them). Status tests for all
four values, including an "ok" report with zero findings.
Do not touch: contracts.py, prompts, settings.yaml, config.py, tools/sources, experiments. No paid calls.
One commit, report <= 10 lines.
