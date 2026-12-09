# Spec 2026-12-09 stream-c: fix main-red interaction + reviewer follow-ups

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-C, branch stream-c, tip ff06d5d.

## Background
Merging stream-c into main (c7d5deb, on top of the stream-b merge 64fad17) turned main red:
`tests/sources/test_openalex.py::test_cache_hit_logs_nothing_and_sends_nothing` fails because
caplog sees INFO lines ("openalex budget" text present). Each branch alone is green. Suspected
cause: `experiments/cli.py:31` `main()` calls `configure_logging("INFO")` on every call, which
changes global logging state for tests that run later (tests/experiments runs before
tests/sources). The merge was reverted on main (9c2eb03).

## Steps
0. IMPORTANT git handling: do NOT rebase onto main and do NOT merge `main` (main contains the
   revert, which would delete your files). Instead bring stream-b in with
   `git merge --no-ff 64fad17 -m "Merge main at 64fad17 (stream-b) into stream-c"`.
   Then run `uv run just test` and confirm the failure reproduces. If it does not, stop and report.
1. Fix the root cause (one commit): logging configuration happens only at the process entry
   point (run.py `__main__`, or a separate entry function), never inside the `main(argv)` that
   tests call; or tests restore logging state. Root cause in production code preferred. Confirm
   the openalex test passes in the full suite and in the order experiments -> sources. Do not
   edit tests/sources/ or config.py.
2. Reviewer follow-ups (one commit each):
   a. runner.py:141: a KeyboardInterrupt/BaseException during a seed must still leave
      metrics.json with a status (e.g. "interrupted") before re-raising.
   b. runner.py:141-142: do not copy `str(exc)` from template exceptions into metrics.json or
      stderr; record the exception type and seed only, log the details via logging (server side).
   c. tests/experiments/test_runner.py:138: replace the `uv run` subprocess with an in-process
      call of the run.py entry path (or `sys.executable` without uv), so the test cannot touch the
      network and stays fast.
   d. tests/experiments/test_example_configs.py:32: do not hard-code "exactly two MIA examples";
      assert at least one example per template instead.

## Acceptance
- `uv run just test` green in the worktree after each commit (base now includes stream-b:
  expected around 1160 passed, 3 skipped, 13 xfailed). No test weakened, none skipped.
- Run the suite twice, once with `uv run pytest tests/experiments tests/sources` to check order.

## Do not touch
Same list as the previous stream-c spec; additionally tools/sources/, tests/sources/, config.py.
Do not touch main or other branches.

## Planned stop
After step 2: final report (max 15 lines) incl. the confirmed root cause.
