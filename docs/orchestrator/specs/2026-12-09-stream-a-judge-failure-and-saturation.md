# Spec 2026-12-09 stream-a: judge failure diagnosis + A2.2 literature saturation loop

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-A, branch stream-a, at main.

## Part 0: FIX FIRST from review of 3e40d7f (one commit, before Part 1)
1. report_markdown.py:47 and :65: `q.passage_id` and `cw.paper_id` go into single-backtick code
   spans unescaped. PaperId allows `doi:10.\d+/\S+` (built from API data, tools/sources/ids.py:15),
   so an id like ``doi:10.1234/a`<img/src=x/onerror=alert(1)>`` breaks out and injects HTML.
   Build code spans like `_fence` (delimiter longer than any backtick run, plus padding) or use
   escape_md. Test with that id and a passage_id containing backticks.
2. report_markdown.py:57 (reasoning) and :117 (idea): text alone on a line that starts with
   "# ", "---", "1. ", "|", ">" renders as a block element. Prefix a label or escape a leading
   block character. Test.
3. escape_md: neutralise GFM extended autolinks in untrusted text (bare `https://`, `www.`), e.g.
   by escaping the `:` or wrapping; test.

## Part 1: diagnose the dev-01 judge failure (offline) and persist failure causes (one commit)
Evidence: /Users/chris/Desktop/Weiterbildung/MLsec-research-planner/runs/e2e/20261209-144901.json
(main 5176ae9, passage ranking on). status FAILED, no assessment; 3 judge LLMCalls with identical
tokens_in 19250 / tokens_out 682 ($0.0064 each). The root-cause warning from guarded_node_call
went to stderr and was lost; it is not in the JSON.
- From code and the saved state (judge_context, plans), explain which path produces 3 attempts
  for one judge step, and which failures (schema parse, reference validation `_refs_exist`,
  quote mismatch, HTTP) could give 3 byte-identical outputs. Do not make any LLM call. If the
  state has enough to re-run validation offline (e.g. the raw output is stored somewhere), do it.
- Report the most likely cause with evidence. If the cause is in Chris-owned territory (prompt,
  quote rule, judge retry policy), stop at the diagnosis and propose; do not change it.
- Plumbing fix: the e2e state JSON must record the failure cause of a FAILED node (exception
  class + sanitized message, API keys removed, same text as the warning), e.g. in the e2e
  script's output dict, not in contracts.py. Also print it in the e2e summary. Test it.
- If LLM-level retries resend a byte-identical request after a deterministic validation failure
  (not an HTTP error), report that as a cost finding with a recommendation; do not change the
  retry policy (Chris-owned threshold) in this task.

## Part 2: A2.2 literature saturation loop (one commit)
Chris decided: after each merge, `after_merge` (routing.py:51) sends another literature round
when ALL hold: the last round added >= 3 new unique papers (after dedupe, by canonical ID),
rounds so far < 3, and the budget guard allows it; otherwise go to build_judge_context.
- Thresholds go into config under `planner:` (e.g. `saturation_min_new_papers: 3`,
  `max_literature_rounds: 3`) with bounds in the existing planner settings model only if the
  model lives in agent-owned config; if adding them needs a config.py change, stop and report
  (shared file).
- Second-round worker tasks: the same sub-questions, with the papers already found passed so
  workers search for what is missing (no new prompt text: reuse worker prompt placeholders that
  exist; if a new placeholder is needed, stop and report).
- Remove the after_merge xfail only when implemented. Tests: 3-round cap, < 3 new papers stops,
  budget guard stop, dedupe across rounds, event emitted per round.

## Acceptance
`uv run just test` green after each commit; no test weakened; offline; decisions logged.

## Do not touch
contracts.py, prompt files, tools/sources/, experiments/, retrieval/, benchmarks/, CLAUDE.md,
docs/handoff.md, model IDs/prices, pyproject.toml/uv.lock. No paid calls; do not run e2e.

## Planned stop
After both commits (or after Part 1's diagnosis if Part 2 hits a stop rule): report (max 15 lines).
