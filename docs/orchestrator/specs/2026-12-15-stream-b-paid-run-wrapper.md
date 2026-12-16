# Spec: stream-b, paid-run wrapper scripts/paid_run.py (2026-12-15)

Implements docs/autonomy.md section 5, B2 to B6 (read it first; it wins over this spec).
Plumbing only. You write code and offline tests; you never start a paid run (B8).

## Interface
    uv run python scripts/paid_run.py --question "..." --stop "..." --runs N --cap-per-run 0.15 \
      [--dry-run] -- <command...>
- <command> must be one of the allowed paid scripts (allow-list in the wrapper):
  `scripts/run_planner_e2e.py`, `scripts/run_eval.py`, plus any other paid script you find under
  scripts/ that calls OpenRouter (list what you included in the report). Anything else: refuse.
- Refuse any argument that points to the test set (benchmarks/novelty/test*.yaml, planted_o3_heldout)
  (B7).
- `--cap-per-run` above `planner.run_budget_usd` (read from settings, 0.15): refuse.
  The command's own per-run budget flag (`--budget` / `--budget-per-run`) must be present and
  <= cap; refuse otherwise.

## Pre-checks (all in billed dollars)
- Worst case = runs x cap-per-run (B3).
- Usage: call the function in scripts/openrouter_usage.py (import or reuse; do not duplicate the
  HTTP code). The key is never printed or logged.
- Day sum (Europe/Berlin date, from the ledger) + worst case <= $0.50.
- Total (ledger) + worst case <= $3.00.
- limit_remaining - worst case >= $2.50 (reserve).
- B6: if usage moved by more than $0.05 since the last ledger "usage after", refuse and print
  "Unexplained spend: ... stop all paid runs and report".
- Any check failing: exit non-zero, friendly one-line reason, nothing run, nothing written.

## Ledger (docs/orchestrator/paid-ledger.md, B4)
- Append the row before the run (date, command, question, stop criterion, usage before; after/
  billed/day sum/total as "pending"), then complete it after the command exits (also on failure
  or Ctrl-C; if usage cannot be read afterwards, mark it "usage after: unknown" and say so).
- Day sum and total are recomputed from the table rows. Keep the existing table format exactly
  (the file already exists with a backfill row; parse it, do not rewrite earlier rows).
- --dry-run: run every pre-check (usage call is free) and print what would be written; no ledger
  write, no command.

## Tests (offline, no network)
- Inject usage and a temp ledger path; cover: each cap refusal, reserve, B6 unexplained spend,
  allow-list, test-set refusal, missing/too-high budget flag, ledger parse/append/complete,
  completion after a failing command, Europe/Berlin day boundary.
- `uv run just test` green.

## Boundaries
- Your edits: scripts/paid_run.py, tests for it, docs/decisions/stream-b.md. Do not edit
  docs/autonomy.md, .claude/, config/*.yaml, the ledger's existing rows.
- Never run the wrapper without --dry-run in a way that would start a paid command; never read .env.
- Report: files, how to check, open issues (e.g. anything in B2-B6 that is ambiguous).
