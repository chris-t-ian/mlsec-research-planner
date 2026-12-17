# Spec: stream-d, UI P1 fix 2: lost panel update, visible status, one Show panel button (2026-12-17)

Base: main 51c4a74 (P1 + polish merged, 2309 passed). Context: specs/2026-12-17-stream-d-ui-p1-panel.md
(K1: every `set_elements` closes and reopens the sidebar) and specs/2026-12-17-stream-d-ui-p1-polish.md.
Sections 9 and 13 of docs/proposals/2026-12-17-ui-redesign-spec.md copied below in full. Same
permissions as P1. The idea text reaches the core unchanged; no change alters an LLM request.
Stop and report if src/, config/ or contracts.py would have to change.

## Evidence (orchestrator browser run, Playwright Chromium 1280x800, replay mode, main 51c4a74)
- dev-01 Gate 2 ("Approve" visible): NO panel in the DOM (`.rp-root` absent) 1.5 s after the
  buttons appeared; panel back only after the click. Gate 1 and Gate 1 after verdict were fine
  (panel back 0.27-0.47 s after the click). Chris saw the same in Safari ("after Design anyway
  the panel disappears"). dev-03 (search between the two updates) was fine.
- Cause hypothesis: after "Design anyway" the decision update ("Designing the experiment") and
  the Gate 2 update are sent within about a second (replayed designer and critic are fast); the
  second `set_elements` arrives during the close/reopen animation of the first and the sidebar
  ends closed.
- The status row renders as a collapsed step "Using Status" / "Used Status": the activity text
  (step output) is only visible when expanded. AC5 intent ("what is it doing now in plain
  words") is not met.
- Every milestone and the run-end message carry a "Show panel" button (clutter; older ones are
  greyed out anyway after a gate answer, K3).

## Items (one commit each)
1. No lost update (AC4): `PanelController` keeps a minimum gap between two consecutive
   `set_elements` calls (constant `PANEL_MIN_GAP_S`, start with 1.2 s; document it), waiting
   inside the send lock before sending if the previous send was more recent. The gate handlers
   must await the panel update (including the wait) BEFORE sending the gate message and the
   buttons, so the panel is open when the buttons appear. A coalescing option is fine too
   (if a newer view is queued during the wait, send only the newest). Tests with a fake clock:
   two updates 0.2 s apart -> second sent after the gap; gate update completes before the ask;
   failure isolation (R4) unchanged. The orchestrator re-measures in the browser afterwards.
2. Visible status (AC5): the current activity text must be readable without expanding, in the
   user view, while running, at gates ("Waiting for your decision.") and at run end. Options:
   the status step `default_open=True` (output visible under the header), or a different
   rendering of the status row that keeps the running indicator. Choose the one that keeps the
   existing tests' guarantees (time order, gate message directly below the status row, one
   status row) and keeps step names avatar-safe (`^[a-zA-Z0-9_ .-]+$`). Note: the orchestrator
   may separately blank the "Using"/"Used" prefix in .chainlit/translations/en-US.json (not
   your file; do not edit it).
3. Only the newest message carries "Show panel": when a new milestone or end message gets the
   action, remove it from the previous message (Chainlit `Action.remove()` or equivalent,
   checked against the installed 2.12.0). Also add it to the error / replay-miss end lines when
   the panel is open (reviewer note). Never on a gate ask (static test stays).
4. Housekeeping: update the stale comment in public/custom.css ("tables scroll inside their own
   box"); add the missing test that the run-end message carries the action.

## Report (max 12 lines)
Commits, test count, changed assertions (file::test, old -> new), chosen option for item 2.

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

