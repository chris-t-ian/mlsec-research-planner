# Spec: stream-d, P2 item 2: citations and LaTeX cleanup in the UI (2026-12-17)

Base: main 7f5c78e (P1 + stepper merged). Chris approved (Dec 17). Sections 9 and 13 of the
redesign spec copied below in full. Same permissions as P1. Display-only: the idea text reaches
the core unchanged; no change alters an LLM request; quote verification is untouched (the
"verified" / "not found in source" marker keeps coming from the existing check on the raw text).

## Problem (Chris, browser screenshots)
- Closest work shows the raw id "arxiv:2508.21146" as heading and inside overlap/difference
  ("arxiv:2508.21146 proposes a local ..."). Chris wants an author-year citation:
  "(Ward et al. 2025)".
- Quotes and texts contain LaTeX residue: `\emph{Generative Likelihood Ratio Attack}`, math.

## Data source (no core change)
`NoveltyAssessment` carries only `judged_paper_ids`. Authors and year are in typed `PaperRef`
objects in the graph state: `PlannerState.judge_context.papers` (and `literature.papers`).
Read them in app/ at the gate interrupt (e.g. graph state snapshot in app/planner_run.py,
read-only) and pass a `paper_id -> PaperRef` map (or a prebuilt citation label map) to the view
builders. If the state is not reachable without a core change: STOP and report (stop rule).
Also usable at Gate 2 (`Gate2Request.assessment`) and at run end (final state).

## Items (one commit each)
1. Citation labels (pure function, app/): from `PaperRef.authors` (family name = last token
   of the first author string, sanitized) and `year`: one author "Ward 2025", two "Ward and Lee
   2025", three or more "Ward et al. 2025"; no year -> "n.d."; no authors -> shortened title
   (max 60 chars, ellipsis); unknown paper -> the plain id. Used as the closest-work heading
   (panel) and in the chat text copies, with the plain id kept in developer view /
   Technical details. In overlap/difference/help text replace exact occurrences of the paper
   id and its alt_ids with "(Label)" (whole-token match only). Tests incl. hostile authors
   (S1: passes panel_text / escape_md), missing fields, duplicates (two "Ward 2025" ->
   "Ward 2025a", "Ward 2025b" optional; log the choice).
2. LaTeX cleanup for display (pure function, app/): `\emph{x}`, `\textit{x}` -> italic span;
   `\textbf{x}` -> bold span (panel: structured segments rendered as React text in <em>/<strong>,
   never HTML strings; chat: Markdown via the existing escape path, then the emphasis markers
   added by code); `\cite{..}`, `\ref{..}`, `\label{..}` removed; `~` -> space; `\%`, `\&`,
   `\_` -> literal; simple math in `$...$` / `\(...\)`: map common commands to Unicode
   (\alpha..\omega, \le, \ge, \neq, \approx, \times, \cdot, \infty, \in, \sum, \log...),
   `^{x}`/`_{x}` -> plain `^x`/`_x` (or Unicode super/subscript for digits), drop the
   delimiters; anything else: strip the backslash command, keep its argument text. Never
   output a raw backslash command. Applied to quotes, overlap, difference, restated idea,
   hypothesis, design text, in panel AND chat text copies. Quote verification and the
   "verified" marker are computed on the RAW text as today.
3. Tests: table-driven cases incl. nested braces, unbalanced braces (no crash, no hang:
   bounded loop), hostile input (property test with hypothesis: never raises, never longer
   than a cap, no backslash command left), S2 static scan still green (no new forbidden
   tokens; italic/bold via React elements only).

## Report (max 12 lines)
Commits, test count, changed assertions, where the PaperRef map comes from.

## 9. Security of the new rendering path

Unchanged: all chat messages, text copies and step rows keep the existing Markdown renderers, `escape_md` and `sanitize_text`; `unsafe_allow_html = false`; no `custom_js`.

New rules for the panel:
- S1 Props are data only, built in `panel_model.py` from typed view models. Every free-text string passes `panel_text()`: removes control characters, bidi overrides and zero-width characters, caps the length per field, adds no Markdown escaping (React shows text literally).
- S2 The JSX file renders strings only as React text children. Forbidden tokens in the file (static test): `dangerouslySetInnerHTML`, `innerHTML`, `<a`, `href`, `src=`, `<img`, `<iframe`, `window.open`, `eval`, `Function(`, `fetch(`, `XMLHttpRequest`, `localStorage`, `@/components/markdown`, `@/components/renderer`, `sendUserMessage`, `updateElement`, `deleteElement`, `callAction`.
- S3 Nothing in the panel is clickable as a link. Paper ids and URL-like text are plain text.
- S4 Banner and error texts are fixed strings selected by status. Exception text never enters props. `request.error` passes `panel_text()`.
- S5 Diagrams take only `DiagramSpec` values (typed config values and static wording).
- S6 Caps: at most 10 evidence entries and 5 quotes each in the panel, total props under 200 KB; beyond that a fixed "more in the report" marker.
- S7 Verdict head only from `NoveltyAssessment.label` or the existing `_verdict_of` logic. The word "novel" appears in no fixed string of `app/` or the JSX file.

## 13. Do not touch

- `src/` completely: core, `contracts.py`, `events.py`, prompts, `report_markdown.py`.
- `config/`, `configs/`, `scripts/`, `benchmarks/`, `eval/`, `data/` (including `data/cache/llm_replay.sqlite3`), `runs/`, `.env`.
- `docs/handoff.md`, `docs/critic-checks.md`, `docs/autonomy.md`, `CLAUDE.md`.
- `.chainlit/config.toml` except the three keys in section 6. `public/theme.json`.
- `pyproject.toml` and `uv.lock`: no new dependency, no Node toolchain.
- Chris-owned wording: threat-model sketch text, `PARAM_NOTES`, verdict forms.
- No paid calls. No change that alters an LLM request.

