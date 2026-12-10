# Spec 2026-12-10 stream-a: O3 LLM overclaiming check, drop N1, critic nits

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-A, branch stream-a, at main f06040a.
Chris decisions 2026-12-10: keep the shared revision counter; drop N1; O3 prompts are
critic_overclaim.md (system) and critic_overclaim_user.md (user, placeholders {idea},
{assessment}, {design}, {config}), both v1.0, Chris-owned, read-only.

## Goal
1. O3 in the critic node (row O3 of docs/critic-checks.md: warning, target design, ref claim):
   - Model: `models.critic` (CriticDeps.llm), structured output OverclaimOut via the existing
     llm.py path (parse policy: one retry with error feedback, then fail).
   - Inputs: idea; assessment = verdict, open_gaps, per closest paper overlap + difference;
     design = rationale, expected_outcome, falsified_if, threats_to_validity; config summary
     (model, data, sample sizes, seeds, metrics) or "none" for prose-only. Assessment, design and
     config enter only inside spotlight blocks (the user prompt marks them untrusted).
   - Each item -> CriticFinding(check=OVERCLAIMING, origin="llm", severity="warning",
     target="design", ref=<claim, truncated safely>, message "O3: <problem> Suggested: <rewrite>"
     <= 800 chars).
   - Guard: an item whose `claim` is not a verbatim span of the design text (QUOTE_MATCHER /
     quote_matches) is dropped and counted in a log line (no text logged). Log this as a
     D-number and flag it for Chris (the prompt demands verbatim; code enforces it).
   - Failure (parse failure after retry, HTTP error, budget stop for the critic call):
     the run does not fail; deterministic findings stand; add warning
     "overclaiming check failed" to Gate 2 payload and ResearchReport.warnings.
   - Budget: the critic LLM call goes through the budget guard (new phase or the existing
     critic phase, worst case of the real prompts, one call x 2 attempts); budget too low ->
     skip O3 with warning "overclaiming check skipped (budget)", not a run stop. Decide and log.
   - Remove OVERCLAIM_LLM_IMPLEMENTED / its pending warning.
2. Drop N1 (Chris): remove the N1 check, its constant and tests. docs/critic-checks.md still
   lists N1; do not edit it (Chris updates the table).
3. Review nits from fcf5e98:
   - test_critic_checks.py:217-220: N5 parametrize as (24575, False), (24576, True); no override.
   - O1 phrases match `\s+` between words ("first\nto", double spaces).
   - Flag-off test compares node and edge sets with the flag-off graph, not only absence.

## Acceptance
- Fake-LLM tests: items -> findings; non-verbatim claim dropped; empty list -> no findings;
  parse failure -> warning, run continues to Gate 2; budget skip -> warning; spotlight test
  (design text with an injection string stays inside the block); O3 warnings never route
  to the designer (warning only).
- `uv run just test` green, offline, no test weakened (N1 tests removed only because Chris dropped
  the row; name them).

## Do not touch
contracts.py, prompts/ (read only), settings.yaml, config.py, tools/sources/, experiments/,
docs/critic-checks.md. No paid calls.
If OverclaimOut / CriticFinding cannot carry what is needed: STOP and report.

## Planned stop
One or two commits, D-number(s), report <= 15 lines.
