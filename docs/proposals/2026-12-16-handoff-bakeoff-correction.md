# Draft for Chris: handoff corrections (bake-off bug), 2026-12-16

docs/handoff.md is Chris-only. Suggested edits:

- Section 10, "Models and prices" table, row main / workers: replace "bake-off winner (Dec 11)"
  with "chosen Dec 11 after a bake-off that turned out invalid (bug: candidates never ran as
  workers, see docs/proposals/2026-12-10-bakeoff-results.md CORRECTION); kept and frozen
  Dec 16 on the dev eval (verdict 86.7 %, citation 75 %)".
- Section 10, "Bake-off (Dec 11)": append "INVALID as a model comparison: every candidate ran
  deepseek-v4.1-flash as worker (tool_client bug, ef555ad). Fixed Dec 16; not rerun (Chris,
  option a)."
- Walkthrough material: add "bake-off bug found by a later code review (a label-only test
  passed; the model inside the runnable was never checked) -> decision kept on dev-eval
  evidence, no rerun".
