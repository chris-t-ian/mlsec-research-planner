# Stream D: second-pass head for "No prior work found among N papers judged" (2026-12-15)

Base: main at 92cc154 (worktree mlsec-planner-D, branch stream-d, fast-forwarded to main first).
Tier: free (UI). Read docs/autonomy.md first.

## Goal
Since 92cc154 the second-pass summaries (step output and `meta["first_assessment"]` of
`judge_second_pass`) carry `n_papers_judged: int` (= `NoveltyAssessment.n_papers_judged`, the
same N as the judge label). app/progress_model.py drops it today, so a second pass with
no_prior_work_found shows no head (5cd16eb removed NPWF from `_VERDICT_HEADS` because N was
missing).

## What to do
1. `_verdict_of` (app/progress_model.py ~l.384) reads `n_papers_judged` when it is a
   non-negative int and builds the NPWF head exactly as `NoveltyAssessment.label` does
   (contracts.py ~l.520, incl. singular/plural wording). Without a valid int: no head, as today.
2. Keep the "(unverified)" rule for already/partially done unchanged; NPWF never gets it (it
   is verified by definition, as in contracts.py `verified`).
3. Tests: NPWF -> head with N (1 and 3 papers, wording equal to `label` for the same N);
   first NPWF -> second partially done and the reverse; missing / non-int / negative / bool
   `n_papers_judged` -> no NPWF head; never "novel"; existing tests unchanged.

## Acceptance
`uv run just test` green in the worktree; no existing assertion loosened; decision-log entry
in docs/decisions/stream-D.md (update the earlier verdict-wording entry).

## Do not touch
src/mlsec_planner/** (incl. contracts.py), prompts/, config/, benchmarks/, CLAUDE.md,
docs/autonomy.md, docs/handoff.md, .claude/. No paid runs, no network.

## Planned stop
After the commit with tests green: report commit, test counts.
