# Spec: stream-d, UI redesign package 1: panel spike app (2026-12-17)

Source: docs/proposals/2026-12-17-ui-redesign-spec.md (approved by Chris). Sections 3, 4, 9 and 13
are copied below in full. Chris decisions: A1 to A3 confirmed (gate buttons in the chat; step rows
hidden by default behind a "Developer view" switch; SVG diagrams in P2).

## Task
Create `tests/app/manual/panel_spike_app.py`: a standalone Chainlit app with FAKE data only that
lets Chris check K1 to K7 in a browser. No graph, no LLM, no network, no import of
`mlsec_planner` core needed (fake dicts are fine). Neither you nor the orchestrator can see a
browser: build it so each K check is one obvious click or message.

For this task only you may create `public/elements/ResearchPanel.jsx` (a minimal spike version
is fine; P1 replaces it) and edit `public/custom.css` (only `rp-` rules, needed for the K2
test). Everything else in section 13 stays untouched; `.chainlit/config.toml` is changed by the
orchestrator on main, not by you.

The app must provide:
1. K1: open the panel (`cl.ElementSidebar.set_elements([...], key=...)`, one `cl.CustomElement`
   named `ResearchPanel`), then update it 5 times (e.g. an action "Update panel x5" with ~1.5 s
   between updates) with a NEW key and the SAME element id each time; the props show a visible
   counter and a long scrollable list plus tabs, so Chris can see whether scroll position and
   the selected tab survive an update.
2. K2: the JSX renders one block styled with Tailwind utility classes and one with `rp-`
   classes from `public/custom.css` using theme variables (`hsl(var(--border))`), each labelled
   ("If this box has a blue border, Tailwind works" etc.).
3. K3: an `AskActionMessage` while the panel is open (both usable?); after Chris closes the
   panel with X, an action that calls `set_elements` again with a new key (does it reopen?).
4. K4: nothing to build beyond the panel; the checklist tells Chris to measure the chat width at
   1440x900 and 1280x800 with history sidebar closed, and offers a toggle between the default
   title (40 %) and title `"canvas"` (50 %).
5. K5: an "Open panel" action on a normal message; send it while an `AskActionMessage` is
   pending and show in the chat whether the callback ran.
6. K6: a collapsed `cl.Step(default_open=False)` with long Markdown output (~200 lines), so
   Chris can reopen the thread from history and look at it.
7. K7: `@cl.set_starters` with two fake starters plus a welcome message from `on_chat_start`.

The JSX must already respect S2 (forbidden tokens) except that the spike may use nothing
beyond `props` and React; it must not use `callAction`, `updateElement` etc.

Deliverables:
- The app and the JSX; a short decision-log entry in docs/decisions/stream-D.md ("spike app
  built; K answers pending from Chris").
- In your final report: the exact start command (run from the worktree is fine for the spike;
  give the main-checkout command too, since Chris will run it from main after merge) and a
  K1-K7 checklist with yes/no questions, at most 10 lines, that the orchestrator passes on
  verbatim.
- `uv run just test` green (the file must not be collected as a test or break
  tests/test_architecture.py; it lives outside core and may import chainlit). One commit.

## 3. Facts about Chainlit 2.12.0 (read from the installed frontend bundle, not yet seen in a browser)

- F1 `ElementSidebar` and `TaskList` share the right column. With the sidebar open the desktop TaskList is not rendered. Do not use `cl.TaskList` in this design.
- F2 `ElementSidebar.set_elements(elements, key)` is ignored when `key` equals the current key, also for `None` twice. Every update needs a new key. An empty list closes the panel.
- F3 The sidebar renders its own copy of the element dicts, keyed by element id. `CustomElement.update()` alone does not refresh the sidebar copy.
- F4 Sidebar width: 40 % by default, resizable; title exactly `"canvas"` gives 50 % and no padding. Below the `md` breakpoint the sidebar is a sheet overlay.
- F5 Custom elements are fetched from `/public/elements/<name>.jsx` and compiled in the browser (works offline). Globals: `props`, `updateElement`, `deleteElement`, `callAction`, `sendUserMessage`, `submitElement`, `cancelElement`. Importable: `react`, `lucide-react`, `@/components/ui/{tabs,accordion,badge,card,table,tooltip,progress,scroll-area,separator,button,...}`. Also importable and forbidden here: `@/components/markdown`, `@/components/renderer`.
- F6 `cl.Step(default_open=False)` exists. `@cl.on_settings_update` and `cl.ChatSettings` with a `Switch` exist. `@cl.set_starters` exists.
- F7 `[UI] default_sidebar_state` controls the left history sidebar (`open` / `closed` / `hidden`).

## 4. Step 0: spike (max 1 hour, before any other work)

Throwaway Chainlit app under `tests/app/manual/`, offline. Answer and log in `docs/decisions/stream-D.md`:
- K1 Second `set_elements` with a new key and the same element id: does the panel update in place (no close/reopen animation, scroll position and selected tab kept)?
- K2 Which styling works in JSX: Tailwind utility classes, or only shadcn components plus classes from `public/custom.css`? If utilities are unreliable, use `rp-` prefixed classes in `custom.css` and theme variables (`hsl(var(--border))`).
- K3 Panel open while an `AskActionMessage` waits: both usable? After the user closes the panel (X), does the next `set_elements` reopen it?
- K4 At 1440x900 and 1280x800 with the history sidebar closed: chat column at least 420 px wide? Is 40 % or `"canvas"` (50 %) better?
- K5 Does an action callback on a normal message ("Open panel") run while an `AskActionMessage` is pending?
- K6 What does a reopened thread show for a collapsed step with long Markdown output?
- K7 (P2 only) Do starters and a welcome message from `on_chat_start` coexist?

Decision rule: K1 fails (close/reopen or visible flicker on every update) -> the panel is updated only at gates and at run end (about 6 updates per run) and the live stepper of P2 is dropped. The panel is unusable even then -> stop, report, fall back to P0 plus a `cl.TaskList` phase list (concept B).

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

