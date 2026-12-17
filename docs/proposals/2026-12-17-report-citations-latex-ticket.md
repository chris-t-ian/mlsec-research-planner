# Ticket: author-year citations and LaTeX cleanup in the final report (2026-12-17)

Status: open, not scheduled. Requested by Chris on Dec 17. It touches core (`src/`), so Chris decides
when it is done. It is a feature, not a bug fix, and the UI freeze starts Dec 20.

## Problem
Since P2 item 2 (merged in c992266), the panel and the chat text copies show papers as
"(Ward et al. 2025)", quote sources as "(Ward et al. 2025, abstract)", and LaTeX as
italic/bold/Unicode. The final "Research plan report" at run end still shows the old form. In the
dev-01 browser run that is 6 raw ids such as `arxiv:2508.21146` and a raw `\emph{...}`. In
dev-03 it is 3 raw ids. The run ends on that report, so readers see two different styles.

## Where it comes from
- `src/mlsec_planner/agent/planner/report_markdown.py`, `render_report_markdown(report)`:
  - the closest-work heading is `_code(cw.paper_id)` (line 112);
  - quote lines use `_code(q.passage_id)` (line 92);
  - overlap, difference and all other free text are passed through `escape_md` without
    LaTeX cleanup.
- Callers: `app/run_end.py:48` (the chat at run end) and `scripts/run_planner_e2e.py:368`
  (writes the report file for e2e runs; it keeps today's output when `citations` is not passed).
  The chat caller That module runs at run end, where the
  app already holds the paper data (the per-run `CitationStore`, filled from
  `judge_context.papers` / `literature.papers`).
- `ResearchReport` (contracts.py:886) has no `PaperRef` data, and it does not need any for this
  ticket.

## Proposed change (no contract change, no LLM request change)
1. Move the two pure display modules from `app/` into core, e.g.
   `src/mlsec_planner/display/`:
   - `app/display_text.py`: LaTeX to segments/plain, bounded, never raises;
   - `app/citations.py`: labels, collision-safe suffixes, id replacement.

   Neither module imports chainlit. Afterwards `app/` imports them from core, and the
   architecture test stays as it is.
2. `render_report_markdown(report, citations=None)`, an optional keyword. When `citations` is
   None, the output stays byte-identical to today, so the existing core tests stay unchanged.
   When `citations` is given:
   - closest-work heading: the label, with the plain id after it in code style
     ("Ward et al. 2025 (`arxiv:2508.21146`)"). The report is the reference document, so it
     keeps the id; the panel does not show it.
   - quote anchor: "(Ward et al. 2025, abstract)" plus the id in code style, using the
     same rule as the chat text copy.
   - ids in overlap, difference, the restated idea and the design prose become "(Label)",
     matched as whole tokens only, as in the app.
   - LaTeX cleanup on all free text before `escape_md`; emphasis added by code, as in
     `shown.md_inline`.
   - Unchanged:
     - the verdict line (`NoveltyAssessment.label`, never reworded);
     - the YAML config block;
     - the verified / not-found marks (still computed on the raw quote);
     - the `filter_markdown` output filter.
3. `app/run_end.py` passes the run's `CitationStore` (scoped to the papers the report shows,
   using the same collision rule as the gates).

## Tests
- Core: the existing `tests/planner/test_report_markdown.py` and
  `test_output_filter_core.py` pass unchanged with `citations=None`.
- New table tests with `citations`:
  - label heading plus id;
  - quote anchor with a hostile location;
  - LaTeX in overlap and in quotes;
  - two papers with the same label get suffixes;
  - an unknown paper keeps its plain id.
- Rerun the S1 hostile-input probe on the new output: no live Markdown, links, images or HTML.
- App: a run-end test showing that the report uses the labels; dev-01/dev-03 replay check
  (all replay hits, $0); browser probe `pw_cite.py` reports 0 raw ids and 0 backslash
  commands at run end.

## Ownership and size
- Stream A: `render_report_markdown` (`src/mlsec_planner/agent/planner/`).
- The orchestrator on main: the module move, because it touches app/ and src/.
- Stream D: `app/run_end.py`.
- Estimate: half a day including review.
- Risks:
  - report text that other tools read: eval, and anything that diffs report Markdown.
    Today the callers are app, scripts/run_planner_e2e.py and tests; check again with
    `grep -rn render_report_markdown` before starting.
  - id-to-label replacement inside prose that core escapes: apply the replacement to the
    raw text before escaping, never to escaped output.

## Out of scope
- KaTeX math rendering (it is not available offline).
- Changing `ResearchReport` or any stored contract value.
