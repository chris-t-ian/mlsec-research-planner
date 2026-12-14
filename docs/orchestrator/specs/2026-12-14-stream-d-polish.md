# Spec 2026-12-14 stream-d: polish from the last three reviews (free, app/ only)

Base: main 97e6138. All items are review nits logged in docs/orchestrator/log.md.

1. Query display (app/progress_model.py sanitize_text): model names and ids are dropped today
   (`Llama-3.1-8B-Instruct`, `Qwen2.5-7B-Instruct`, `Meta-Llama-3-8B-Instruct`,
   `arXiv:2508.21146`). Apply the length / letter-digit-mixing credential check per segment
   split at `-` and `.` (keep the 40-char word bound and all prefix rules), and allow the single
   form `arXiv:<id>` / `arxiv:<id>` (id = digits.digits with optional vN). Also drop the word
   after `bearer`, `password`, `passwd`, `token`, `secret`, `key` when no colon follows
   (case-insensitive). Keep every existing probe test green; add the model-name cases as
   "kept" tests, `Zq9X-v7Lm-4Kp2-Wd99`-style hyphen-grouped values: decide and log (shown or
   dropped), with a test for the decision. Linear time stays (timing test).
2. Run end after a gate timeout: app/run_end.py says "The run was stopped at your request."
   right after the inactivity notice. Show a distinct line for a timeout stop (the loop knows it
   stopped because of a timeout; pass that through without touching core).
3. Tests for the AskUserMessage timeout paths (refined idea text at Gate 1, revise feedback at
   Gate 2): both return a stop decision with the notice.
4. tests/app/test_planner_run.py logging guard: also assert a named noisy logger (e.g. httpx)
   gets its level back.
5. docs/decisions/stream-D.md: record the final query-display rules.

Do not touch: anything outside app/, tests/app/, docs/decisions/stream-D.md.
Acceptance: `uv run just test` green, report max 10 lines.
