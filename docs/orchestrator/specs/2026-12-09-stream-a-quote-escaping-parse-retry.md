# Spec 2026-12-09 stream-a: verbatim quote escaping, saturation count, parse-failure retry policy

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-A, branch stream-a (tip 5aad85c).
Do not rebase or merge main (main 0a89dc2 now has saturation_min_new_papers: 3 in settings.yaml;
no conflict expected). The orchestrator merges.

## Part 1: review FIX FIRST (one commit)
- report_markdown.py:23 `_SPECIAL`: add `*`, `_`, `~`, `&` (backslash escapes), so quotes shown
  as verbatim evidence keep their visible characters. Test by rendering with a CommonMark/GFM
  renderer if one is already a dependency (do not add one); otherwise assert the escaped
  string. Cases: `x*y*z`, `_a_`, `~~s~~`, `a &amp; b &#x41;`.
- nodes.py:400: count new papers as canonical IDs (after dedupe) not seen in any earlier round,
  instead of `len(papers) - len(before)` (dedupe merges can make the diff 0 or negative). Test the
  merge case.

## Part 2: parse-failure retry policy (Chris decision 2026-12-09; one commit)
Chris explicitly approved changing `src/mlsec_planner/llm.py` for this:
- On `_ParseFailure` (structured output or tool-call parsing), do NOT resend the identical
  request. Retry exactly once with the parsing error appended as feedback (a short user/system
  message naming the failing field(s) and the validation message, never the model's raw output
  or any retrieved text), then fail.
- HTTP/429/5xx/timeout retries stay as they are (settings.llm.max_retries).
- Record `parsing_error` (field + message, truncated, no raw text) on the failure so the
  guarded_node_call warning and the e2e `failures` entry show it.
- Every attempt stays one LLMCall and is budget-checked before it runs (existing guard).
- Tests with fake chat models: identical-failure case makes exactly 2 calls, the second
  containing the error feedback; success on retry; HTTP error path unchanged (3 attempts); the
  feedback never contains raw output; budget refusal before the retry.
- Decision logged (D-number).

## Acceptance
`uv run just test` green after each commit; no test weakened; offline.

## Do not touch
contracts.py, prompt files, tools/sources/, experiments/, retrieval/, benchmarks/, CLAUDE.md,
docs/handoff.md, settings.yaml, model IDs/prices, pyproject.toml/uv.lock. No paid calls.

## Planned stop
After both commits: report (max 15 lines).
