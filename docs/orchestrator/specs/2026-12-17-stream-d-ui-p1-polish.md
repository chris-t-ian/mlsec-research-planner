# Spec: stream-d, UI redesign P1 polish (2026-12-17)

Base: main with P1 merged (79d24b6, follow-up 5018faf). Context: specs/2026-12-17-stream-d-ui-p1-panel.md
(K results, rulings R1-R5) and docs/proposals/2026-12-17-ui-redesign-spec.md. Sections 9 and 13
copied below in full. Same permissions as P1 (app/, public/elements/ResearchPanel.jsx,
public/custom.css, chainlit.md, tests). The idea text reaches the core unchanged; no change alters
an LLM request. Stop and report if core, config/ or contracts.py would have to change.

## Chris's browser click-through (Dec 17), from main, replay mode
- Panel loads and works; JSX compiles; self-test app: nothing clickable, no image, no HTML, no
  request to evil.example, layout intact, long token wraps.
- (a) The panel renders as plain unformatted lines: title, breadcrumb, lead, banner, counts and
  section headings all look the same.
- (b) The Parameters table makes the WHOLE panel scroll horizontally at 1280x800 (AC12 fail).
- (c) After "Design anyway" the panel disappears (remount after the decision update, K1); Chris
  wants a way to bring it back himself.
- (d) Reopened run: content complete, but the history sidebar does not open (under investigation
  by the orchestrator with Chris; not part of this package unless found to be caused by app/ or
  public/ files: then report, do not guess).

## Items (one commit each; order by value if time runs short: 2, 1, 3, 4, 5)
1. Formatting. K2: only rp- classes in public/custom.css with theme variables plus allowed
   shadcn components; no Tailwind utilities. Clear hierarchy per tab: banner as a callout row
   with the demo badge; section headings (e.g. "How I understood it", "Questions",
   "Assumptions", "Closest work", "Parameters", "Critic checks", "Design"); experiment
   breadcrumb small and muted; title large and bold; hypothesis lead visually distinct;
   "Plan only" banner as a callout; counts as badges; verdict head prominent; quotes as
   indented blocks with a "verified" marker or a struck "not found in source"; questions as
   numbered blocks with their queries and reason. Text only as React text children (S2);
   nothing clickable.
2. No page-level horizontal scroll at the default 40 % sidebar of a 1280 px window (~500 px):
   Parameters (both groups) and critic checks as stacked rows (label bold; value; "Allowed:
   ..."; "Why: ..."; check badge), not a wide table; every long token wraps (`overflow-wrap:
   anywhere` on the root, no horizontal overflow). Add a robust static test for it.
3. "Show panel" action (pulled forward from P2; K5 yes: a normal-message action callback runs
   while an AskActionMessage is pending; K3: buttons on OLDER messages grey out after an ask is
   answered, so attach it to NEW messages only). Add `cl.Action` "Show panel" to each milestone
   message and to the run-end message, never to an AskActionMessage (that would answer the
   gate). The callback re-sends the controller's CURRENT PanelView with a new key and the same
   element id, through the same lock and failure handling (R4); no LLM, no core call. Without a
   panel for the session (reopened thread, restarted process) it sends the fixed line "The
   workspace is only available while the run is open." Closing stays the panel's X. Tests:
   re-send of the current view with a new key; the no-panel case; the action is never added to
   a gate ask.
4. Chris's decision: the panel verdict head and the Experiment tab verdict line drop the
   " (sources: ...)" tail, exactly as the chat Gate 1 head does (reuse the same helper). AC13
   becomes: head == label with that tail removed. List changed assertions.
5. Chris's decision: proper singular/plural in the Gate 2 text and wherever counts are shown
   ("1 warning", "2 warnings", "1 blocker", "1 more time", "2 more times"). Tests for 0, 1, 2.

## Report (max 15 lines)
Commits, test count, every changed assertion (file::test, old -> new), what Chris will see.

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

