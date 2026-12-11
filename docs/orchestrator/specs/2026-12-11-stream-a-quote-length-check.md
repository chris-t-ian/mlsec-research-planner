# Spec 2026-12-11 stream-a: quote length rules move into the quote check

Chris (2026-12-11): contracts QuoteOut.quote is now min_length=1, max_length=1000 (sanity bound,
dd0e183). The length rules move into the judge quote check and the critic re-check:
- longer than 500 characters -> failed quote, reason "longer than 500 characters"
- shorter than 20 characters -> failed quote, reason "shorter than 20 characters"
Then the normal judge path: problems -> the one judge retry (judge_retry.md) -> still failing ->
failed_quotes. Length = len() of the raw quote string, as the old contract bound was.

Do not touch contracts.py, prompts/, benchmarks/, config/*.yaml, CLAUDE.md.

## Changes (src/mlsec_planner/agent/planner/)
- One shared definition: constants QUOTE_MIN_CHARS = 20, QUOTE_MAX_CHARS = 500 (comment: values
  owned by Chris, 2026-12-11) and a function returning the failure reason or None for a
  (quote, passage text) pair: length rules first, then contracts.quote_matches ("not found
  verbatim"). Used by both the judge check and the critic re-check, the way QUOTE_MATCHER is
  shared today (critic_checks.py:27).
- nodes.py `_check_judgement`: a length violation is a problem line in the same style as today,
  e.g. `passage <id>: quote longer than 500 characters` / `... shorter than 20 characters`
  (do not echo a >500-char quote in full in the problems block; truncate it to its first 80
  characters + "..."), and the quote goes to failed_quotes like a non-matching one.
- critic_checks.py re-check: a quote violating the length rules counts as unverified exactly like
  a non-matching quote today (same rows, same severities). The reason appears in the finding text.
- failed_quotes stays list[QuoteOut] (no contract change): the reason lives in the retry problem
  line, the judge step event and the critic finding text, not in the stored assessment.
- Docstrings that mention the 500/20 contract bounds are updated.

## Tests (offline)
- judge: 19-char, 20-char, 500-char, 501-char, 1000-char quotes that match verbatim -> only 19 and
  501/1000 fail with the right reason; a failing length triggers the judge retry; problem line for
  a long quote is truncated; a quote failing after the retry lands in failed_quotes.
- critic re-check: same boundaries.
- a NoveltyOut with a 600-char quote now parses (no parse failure) and ends in failed_quotes.
- `uv run just test` green. Never loosen an existing test; if one asserts the old 500 bound on
  QuoteOut, report it instead of changing it.

Report back: commit, files, how to check, open issues.
