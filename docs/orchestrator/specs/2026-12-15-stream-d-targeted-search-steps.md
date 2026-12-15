# Stream D: progress steps for targeted search and the second judge pass (2026-12-15)

Base: main at f07b270 (worktree mlsec-planner-D, branch stream-d, rebased/ff onto main first).
Tier: free (UI). Read docs/autonomy.md first.

## Goal
Since 1a8c1d2 the planner graph emits two new step ids that `app/progress_model.py` does not
know, so the UI shows them as raw ids without payload:

- `targeted_search` (src/mlsec_planner/agent/planner/targeted_search.py:202-221)
  - start input: `{"terms": list[str], "closest": list[str]}`
  - finish output: `{"terms": list[str], "papers": list[str], "chunks_added": int, "passage_ids": list[str]}`
  - finish metadata: `{"skipped_external_only": list[str], "skipped_no_chunks": list[str], "index_unavailable": bool, "second_judge_pass": bool}`
- `judge_second_pass` (same file, :251-253 and :268-282)
  - start input: `{"first_assessment": summary | None, "passages": int}` (or None on the budget-skip path)
  - finish output: summary of the second assessment or None
  - finish metadata: `{"first_assessment": summary | None, "replaced": bool}`, optional
    `"warning": str`, `"skipped": "budget"`, and the guarded-call failure key (`failure_meta`)
  - summary = `{"verdict", "uncovered_dimension", "confidence", "quote_passage_ids", "failed_quotes"}`
- `budget_guard:judge` is also emitted before the second pass (already known).

## What to do
1. Add both kinds to `_KNOWN` in app/progress_model.py with human names ("Targeted search",
   "Novelty judge, second pass"), no group (top level, like "judge"). Whitelist only fields
   the existing field types can render safely. Suggested: targeted_search output
   `chunks_added: int`, meta `second_judge_pass: bool`, `index_unavailable: bool`; terms and
   paper ids only if shown through the existing escaped/allowlisted text path (terms come
   from the user's idea text: escape_md, clip). judge_second_pass: output verdict (as for
   "judge"), meta `replaced: bool`, `skipped: enum`, and the warning as one friendly line.
   If a list or nested dict type is needed, add the smallest new field type with the same
   escaping and truncation as existing text, and test it.
2. The warning shown to the user must not contain exception text, stack traces or keys;
   show the core's reason string escaped and clipped, or a fixed friendly line keyed on
   `skipped` / `replaced is False`.
3. Show the first verdict next to the second when `replaced` is true (e.g. "partially done
   -> already done"), using the same verdict wording as the judge step. Never the word
   "novel".
4. Tests (tests/app/): add both ids to INVENTORY in test_progress_model.py; per new step a
   start/finish rendering test incl. the budget-skip path, the failed-pass path (warning +
   failure key), and an injection case (a term with a link, image, `https://`, `@`, HTML)
   that renders to no live link (reuse the autolinks() checker from test_safe_text.py).

## Acceptance
- `uv run just test` green in the worktree; no existing test loosened.
- No change outside app/ and tests/app/ (plus docs/decisions/stream-D.md entry).

## Do not touch
src/mlsec_planner/** (incl. contracts.py), prompts/, config/, benchmarks/, CLAUDE.md,
docs/autonomy.md, docs/handoff.md, .claude/. No paid runs, no network.

## Planned stop
After the commit(s) with tests green: report commit range, test counts, decisions.
Stop earlier and report if the event payload would need a core change.
