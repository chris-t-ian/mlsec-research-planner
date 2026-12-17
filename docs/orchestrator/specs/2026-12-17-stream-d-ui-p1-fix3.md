# Spec: stream-d, UI P1 fix 3: panel element display="side" (2026-12-17)

Base: main b1beba3 (P1, polish, fix-2 merged; 2318 passed). Context: specs/2026-12-17-stream-d-ui-p1-panel.md,
-p1-polish.md, -p1-fix2.md. Sections 9 and 13 of the redesign spec copied below in full. Same
permissions as P1. The idea text reaches the core unchanged; no change alters an LLM request.
Stop and report if src/, config/ or contracts.py would have to change. Do not edit .chainlit/.

## Evidence (orchestrator, Playwright trace of the WebSocket frames + DOM every 200 ms, dev-01)
After the "Design anyway" click: set_sidebar_elements key :5 at 0.41 s (panel closes 0.63 s,
reopens 0.85 s = the K1 remount), set_sidebar_elements key :6 (Gate 2 view) at 1.50 s, panel
stays open; then the "Diagrams" message with Plotly elements and the Gate 2 ask at 6.23 s ->
panel closed at 6.25 s while the Approve buttons show (AC4 fail; fix-2's min gap did not help).

Cause, Chainlit 2.12.0 frontend (frontend/dist/assets/index-*.js, message list component):
`useEffect(() => { const D = r.filter(V => V.display === "side"); if (D.length === 0) {
x.current = new Map; v.current = []; u(void 0); return } ... u({title: D[D.length-1].name,
elements: D}) }, [r])` where r = all session elements and u = the sideView setter. Every change
of the session element list (any element sent: our panel element itself via
`element.send(for_id="")` inside `ElementSidebar.set_elements`, or the Gate 2 Plotly figures)
closes the sidebar unless some element has display "side". This explains both the Gate 2 close
and very likely the K1 close/reopen on every update.

## Items
1. Create the ResearchPanel `cl.CustomElement` with `display="side"` (verify the parameter in
   the installed 2.12.0). Keep the sidebar title "Research workspace" if possible (the effect
   above sets the title to the element's `name`, which must stay "ResearchPanel" for the JSX
   lookup: check what the user sees and log it; if the title shows "ResearchPanel", report it,
   do not rename the JSX file).
2. Exactly one side element per session at any time: the effect shows ALL session elements with
   display "side". A new run must not leave the previous run's panel element in the list
   (remove it with `remove()` / `remove_element`, or reuse one element id per session; choose,
   log, test). Closing the panel (X) and "Show panel" must still work: check how X interacts
   with the effect (X sets sideView undefined; the next element change would reopen it: that
   is acceptable only at our update points; report what happens on unrelated element sends).
3. Keep PANEL_MIN_GAP_S only if still needed; if display="side" makes updates in-place, the gap
   may go to a small value: leave 1.2 s unless the tests show it is unnecessary, and say so.
4. Tests (offline, fake emitter): the panel element carries display "side"; one side element
   per session across two runs; Plotly/other elements sent while the panel is open do not
   remove the panel element. Static/unit only; the orchestrator re-measures in the browser
   (Gate 2 panel present, close/reopen gone or not).

## Report (max 10 lines)
Commits, test count, changed assertions, the title observation, item 2 choice.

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

