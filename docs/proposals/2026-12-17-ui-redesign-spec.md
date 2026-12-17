# Spec: stream-d, UI redesign "chat + workspace panel" (2026-12-17)

Written by the chat on Dec 17 against main at the end of Dec 16 (2199 passed, contracts 1.0.7, Chainlit 2.12.0 as installed in `.venv`). Concept chosen by Chris: A on Chainlit. Where this spec and the Experiment Card spec (`claude/spec-stream-d-experiment-card.md`) disagree about layout or wording, this spec wins; the card rules (deterministic rendering, typed values in diagrams, no LLM in rendering) stay.

## 1. Goal

The chat is for the conversation and the decisions. A panel on the right shows the current artefact (plan, verdict, experiment plan, report). A normal user sees what the agent is doing now in plain words and never sees pipeline ids or counters unless the developer view is on.

Problems this fixes (click-through Dec 16):
- No overview: plan, about 100 step rows, card and report in one stream.
- "What is it doing now" unclear; page looked finished or hung.
- Developer information in the user view ("Gate 1 · pivot 0 · pivots left 2", `mia-tvae-adult-cpu-k10` as title, regex bounds).
- Parameter choices not transparent (who chose a value, inside which range, why).
- Old project name in the header.

Non-goals: no new framework, no new gate actions, no change to what the agent does, no result plots, no execution.

## 2. Assumptions (Chris did not answer these; change them before kickoff if wrong)

- A1 Gate buttons stay in the chat (`cl.AskActionMessage`, the tested path). The panel is read-only.
- A2 Step rows and ids are hidden by default; a "Developer view" switch in the chat settings shows them.
- A3 Diagrams are redrawn as SVG inside the panel from the existing typed `DiagramSpec` (package P2). Cut line: keep the Plotly figures in the chat.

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

## 5. Layout

```
+-------------------------------------+------------------------------------------+
| MLsec Research Planner              | Research workspace        [demo run] [x] |
+-------------------------------------+------------------------------------------+
| You: <idea>                         | Plan > Search > Verdict > Design > Review|
|                                     |  > Report            (stepper, P2)       |
| Plan approved.                      |------------------------------------------|
| Search finished: 3 rounds, 27 papers| [Plan] [Verdict] [Experiment] [Report]   |
| Verdict: Already done.              |------------------------------------------|
| You chose: design anyway.           |  content of the selected tab             |
| > Research plan - text copy         |                                          |
| > Experiment plan - text copy       |                                          |
| o Waiting for your decision         |                                          |
| The experiment plan is ready ...    |                                          |
| [Approve] [Send back] [Stop]        |                                          |
+-------------------------------------+------------------------------------------+
| Type your message...                |                                          |
+-------------------------------------+------------------------------------------+
```

Chat (left), top to bottom in time order:
- the idea, one-line milestones (fixed wording plus typed counts), collapsed text copies of plan and experiment plan (for reopened chats and a closed panel), the live status row (existing `ChainlitStatus`), the gate message with buttons, at the end the Markdown report and the cost line.
- Developer view on: additionally all step rows exactly as today.

Panel (right), one `cl.CustomElement` named `ResearchPanel`:
- Header: demo badge when `llm.replay_mode == "replay"`, banner line (state of the run in plain words), stepper (P2).
- Tabs: Plan, Verdict, Experiment, Report. A tab without content yet is disabled.

Tab contents:
- **Plan:** the idea as entered; "How I understood it" (restated idea); topic as a plain label; key terms as badges; the sub-questions as "Question 1..3", each with its search queries and the reason; assumptions; after a refinement the papers avoided from the previous attempt; "You can refine the idea N more time(s) after a verdict." only when N is relevant.
- **Verdict:** the verdict label exactly as `NoveltyAssessment.label` gives it; confidence; one fixed help line per verdict type; closest work: paper id (plain text), overlap, difference, quotes with "verified" or "not found in source" (struck through). Between the judge step and the next gate only the verdict head is known: show it with "Evidence follows with the next step."
- **Experiment:** title built from typed config values; hypothesis as lead; the banner "Plan only. ..." (existing constants); "Design anyway" note; counts (passed, warnings, blockers); run grid; pipeline diagram and threat-model sketch (P2: SVG); **Parameters** (section 7); critic checks; design text (rationale, expected outcome, falsified if, threats to validity) with findings attached as today; "Technical details" (collapsed, developer view only): experiment id, template key, revision, check row ids.
- **Report:** final status line, cost and number of LLM calls (typed values from the final state), "The full report is in the chat."

## 6. Architecture and files

Rules that stay: `app/` holds no logic; core never imports Chainlit; everything shown comes from typed contract objects or typed event fields; rendering is deterministic.

New:
- `app/panel_model.py` (pure: no chainlit, no plotly). Frozen Pydantic view model `PanelView` and builders from `Gate1View`, `ExperimentCard`, `DiagramSpec`, the verdict head, the final `PlannerState`. `to_props() -> dict` returns JSON-safe data with `"v": 1`. `panel_text(text, limit)` for every free-text value (section 9).
- `app/phase_model.py` (pure). `PHASES` and `PhaseTracker`: consumes `(event kind, step_id, output, metadata)` and gate/run signals, returns the phase list `[{key, label, status, note}]`, status in `pending | running | waiting | done | stopped`.
- `app/panel_render.py` (Chainlit). `PanelLayer` protocol (`show(view)`, `close()`), `ChainlitPanel` implementation: one element id per run, new key per update (`f"{run_id}:{rev}"`), title "Research workspace". `PanelController`: holds the current `PanelView` (replaced atomically under a lock), increments `rev`, sends through the same `run` callable the `ProgressSink` uses when called from worker threads. A render failure is logged and never breaks the run.
- `public/elements/ResearchPanel.jsx` (one file).
- `tests/app/manual/panel_selftest_app.py`: minimal Chainlit app that opens the panel with the injection fixture (manual security check, section 9).

Changed:
- `app/planner_chat.py`: create the panel controller per run, pass gate requests and the final state to it, send milestones, read the developer flag.
- `app/progress_render.py`: user view uses a quiet step layer (no rows) while status, counters and replay-miss tracking keep working; a phase callback feeds `PhaseTracker`. Developer view: unchanged behaviour.
- `app/gate1_model.py`, `app/gate1_render.py`, `app/card_render.py`, `app/card_model.py`, `app/card_markdown.py`: wording and grouping (sections 7 and 8); gate messages become short; the full Markdown goes into a collapsed text-copy step.
- `app/main.py`: chat settings switch, `on_settings_update`, optional "Open panel" action callback.
- `.chainlit/config.toml`: exactly these keys: `[UI] name = "MLsec Research Planner"`, `description` (new one-liner), `default_sidebar_state = "closed"`. Nothing else.
- `chainlit.md`, `public/custom.css` (only `rp-` rules if K2 requires them).

Phases (stepper labels are fixed strings):

| Phase key | Label | Core step kinds |
| --- | --- | --- |
| plan | Plan | planner; Gate 1 without verdict = `waiting` on this phase |
| search | Literature search | literature_worker, merge, literature_round |
| verdict | Verdict | build_judge_context, judge, targeted_search, judge_second_pass; Gate 1 after a verdict = `waiting` on this phase |
| design | Experiment design | designer, critic |
| review | Your review | gate2 |
| report | Report | writer |

`budget_guard` changes no phase. Notes are typed: "round 2 of 3", "3 rounds, 27 papers", "refinement 1 of 2", "revision 1 of 2".

## 7. Wording and transparency (package P0, independent of the panel)

All texts below are proposals; Chris confirms or edits them before merge. Verdict wording rules are unchanged: only "already done", "partially done", "no prior work found among N papers judged"; never "novel". "Validated experiment plan", never "experiment results".

User view (developer view keeps today's detail):

| Today | New |
| --- | --- |
| Header "ML Privacy & Security Research Assistant" | "MLsec Research Planner" |
| `Gate 1 · pivot 0 · pivots left 2` | removed; where relevant: "You can refine the idea 2 more times after a verdict." |
| `Topic: membership_inference` | "Topic: Membership inference" (`TOPIC_LABELS`, fallback: underscores to spaces, first letter upper case) |
| `q1`, `q2`, `q3` | "Question 1", "Question 2", "Question 3" |
| Card title = `experiment_id` | For `mia_gen_lra`: "Gen-LRA membership inference on TVAE synthetic data (Adult)", built from the typed fields attack, generator, dataset through label maps. Stub templates: template label. Prose-only: unchanged |
| `mia_gen_lra · revision 0 · Gate 2` | "Experiment plan"; "Revision 1 of 2" only when revision > 0 |
| Buttons Gate 1 "Continue" | first pass "Start the search"; after already done "Design anyway". Contract action stays `continue` |
| Check ids (C1, T1) in user text | plain check label; ids only in developer view and in "Technical details" |

Gate messages (chat):
- Gate 1, first pass: "Your research plan is ready. It is shown in the panel on the right. Start the search with this plan, refine your idea, or stop."
- Gate 1 after already done: "Verdict: Already done. The closest work and the quotes are in the panel (tab Verdict). You can design the experiment anyway as a replication, refine your idea (N left), or stop." With no refinements left: "Refining is no longer available."
- Gate 2: "The experiment plan is ready for your review (tab Experiment): P checks passed, W warnings, B blockers. Nothing was executed. You can send it back to the designer N more time(s)."
- `request.error` is shown above the message as today (escaped).

Milestones (chat, one line each): "Plan approved. Searching the literature." / "Idea refined. Planning again." / "Search finished: R rounds, P papers." / "Verdict: <head>." (sent when the verdict is final: at Gate 1 with a verdict, when the designer starts, or at run end, whichever comes first) / "You chose: design anyway." / "Sent back to the designer (revision n of 2)." / "Experiment plan approved."

Parameters (the transparency fix). One sentence above the table: "The designer model proposes the values. Code checks every value against the allowed range of the template before you see it; values outside the range are rejected."

| Group | Fields | Columns |
| --- | --- | --- |
| Chosen by the designer | all config fields not in `FIXED_FIELDS`, except `experiment_id` and `hypothesis` | Parameter (label), Value, Allowed range, Why this range, Check |
| Fixed by the template | `FIXED_FIELDS` | Parameter, Value |
| Technical details (developer view) | `experiment_id`, field names, regex bounds, check row ids | as today |

- Rows still come from iterating `model_fields` (no hand-written row list). `ParamRow` gains `label` and `group`.
- `PARAM_LABELS` proposal for `mia_gen_lra`: generator "Generator model", generator_epochs "Generator training epochs", n_members "Training records |T|", n_synthetic "Synthetic records |S|", n_reference "Reference records |R|", n_target_members "Evaluated members", n_target_nonmembers "Evaluated non-members", k "Gen-LRA neighbourhood size k", baselines "Baseline attacks", metrics "Primary metrics", secondary_metrics "Secondary metrics", seeds "Random seeds", template "Template", dataset "Dataset", attack "Attack". Unknown field: field name with underscores replaced.
- Allowed range in words from the schema: "10 to 2,000", "one of: tvae, ctgan", "at least 3 values". A regex pattern is never shown in the user view.
- "Why this range" = existing `PARAM_NOTES` (Chris-owned, unchanged). The compute row and the hypothesis stay as they are (hypothesis is the lead, not a parameter).

## 8. States and what drives them

Triggers are of three kinds: EventSink events (worker threads), gate requests (handler side), run lifecycle in `handle_idea`.

| # | State | Trigger | Panel | Status row | Chat |
| --- | --- | --- | --- | --- | --- |
| 1 | Idle | `on_chat_start` | closed | none | welcome; in replay mode the demo line and, if needed, the recording problem line (existing) |
| 2 | Run started | valid idea in `on_message` | opens: tab Plan with the idea, banner "Planning the research" | "Planning the research" | user message, demo line (existing) |
| 3 | Planning | `step_started planner` | phase plan running (P2) | as 2 | |
| 4 | Gate 1 | `Gate1Request`, `assessment is None` | Plan tab filled, banner "Waiting for your decision", plan `waiting` | "Waiting for your decision." | text copy "Research plan - text copy" (collapsed), gate message with buttons |
| 5 | Gate 1 answered | decision continue / refine / stop | continue: plan done. refine: Plan tab cleared, banner "Planning again". stop: see 13 | "Applying your decision" | milestone |
| 6 | Searching | first `step_started literature_worker` of a round; `step_finished literature_round` | search running, note "round r of m"; at the end "R rounds, P papers" (P2) | "Searching literature: round r of m, worker qX" (existing) | at the end milestone "Search finished ..." |
| 7 | Judging | `step_started` of build_judge_context / judge / targeted_search / judge_second_pass; `step_finished judge` | verdict running; after the judge: Verdict tab with the head only | existing fixed texts | |
| 8 | Gate 1 after a verdict | `Gate1Request` with assessment | Verdict tab complete and selected, banner "Waiting for your decision", verdict `waiting` | waiting | text copy updated (plan plus verdict, existing `gate1_markdown`), gate message; milestone "Verdict: ..." |
| 9 | Designing, checking | `step_started designer`, `step_started critic` | design running, note "revision n of 2" when n > 0 | "Designing the experiment" / "Checking the design" | milestone "Verdict: ..." if not sent yet |
| 10 | Gate 2 | `Gate2Request` | Experiment tab complete and selected; Verdict tab complete (from `request.assessment`); review `waiting` | waiting | text copy "Experiment plan - text copy" (existing `card_markdown`), gate message |
| 11 | Revision | Gate 2 decision revise | previous plan stays visible with banner "Revision in progress. This is the previous version."; design running | "Applying your decision", then 9 | milestone "Sent back to the designer ..." |
| 12 | Run end, completed | final state COMPLETED | Report tab filled and selected, banner "Finished", all phases done | "Finished." | report Markdown (existing), cost line |
| 13 | Stopped by user, timeout | decision stop; ask timeout | banner with the fixed line, current phase `stopped` | "Stopped before it finished." | existing lines (`STATUS_LINES`, `TIMEOUT_STOP_LINE`) |
| 14 | Failure | setup error, run failed, budget exhausted, replay miss, rate limit, invalid idea | open panel: banner with the same fixed line as the chat, current phase `stopped`; invalid idea, rate limit and setup error before the run: panel stays closed | stopped | existing fixed lines; never a traceback, key or prompt |
| 15 | Demo mode | `llm.replay_mode == "replay"` | demo badge in the header; Report tab adds "(recorded run)" to the cost | unchanged | existing demo lines |
| 16 | Reopened chat | thread opened from the history | none (not persisted) | none | read-only history: idea, milestones, both text copies, report. No resume |

Rules:
- The selected tab changes by itself only when a new artefact arrives (rows 4, 8, 10, 12). Otherwise the user's choice stays.
- Panel updates happen only at the triggers in this table. With P1 only rows 2, 4, 5, 8, 10, 11, 12, 13, 14 update the panel (no stepper).
- The UI never changes an LLM request: the idea text reaches the core unchanged, so the recorded demo runs (dev-01, dev-03) stay valid.
- If a state needs an event field that core does not emit: stop and report (no core change).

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

## 10. Packages and cut line

| Package | Content | Estimate |
| --- | --- | --- |
| Spike | section 4 | 1 hour |
| P0 | section 7 in the existing chat UI: name, labels, titles, gate texts, grouped parameters in `card_markdown`, config keys, `chainlit.md` | 0.25 day |
| P1 | `panel_model`, `panel_render`, `ResearchPanel.jsx` with tabs Plan / Verdict / Experiment (diagrams still Plotly, sent in the chat as one short "Diagrams" message at Gate 2), text copies, short gate messages, milestones, quiet user view, developer switch, security tests, self-test app | 0.75 day |
| -- cut line -- | | |
| P2 | live stepper (`phase_model`), SVG diagrams in the panel, Report tab, "Open panel" action on milestones, demo starters (replay mode only; the exact idea strings come from Chris, the replay keys depend on them) | 0.5 day |

Order: spike -> P0 -> review and merge -> P1 -> click-through by Chris (replay mode, dev-01 and dev-03) -> P2. Each package is mergeable on its own. One stream-d session, no parallel implementation subagents. Latest merge of P1: Dec 18 evening. UI freeze: Dec 20. Dec 21 and 22 bug fixes only.

## 11. Acceptance criteria

- AC1 Header and README text say "MLsec Research Planner"; the old name appears nowhere in `app/`, `.chainlit/config.toml`, `chainlit.md`.
- AC2 User view, complete replay run of dev-01 (already done, design anyway) and dev-03 (partially done): the chat contains no step rows, no "pivot", no experiment id, no check row ids, no regex. It contains at most 16 rows before the report (dev-01 with two Gate 1 passes is the longest case).
- AC3 Every gate message is the last row of the chat when it appears, directly below the status row "Waiting for your decision.".
- AC4 At each gate the panel shows the artefact the gate is about (Gate 1: plan; Gate 1 after a verdict: verdict with quotes; Gate 2: experiment plan) before the buttons appear.
- AC5 While the graph runs, the status row always shows a running state with one of the fixed activity texts; at no time during a run is there neither a running status nor a gate message.
- AC6 Parameters: two groups, plain labels, allowed range in words, "why" column filled where `PARAM_NOTES` has an entry, the explanatory sentence above the table. In the text copy and in the panel.
- AC7 Developer view on: step rows as today; existing tests that pin step rows pass with the flag set in their fixture and no assertion changed.
- AC8 Gate actions, decisions, timeouts, error re-ask loops and input checks (`check_idea` on the refined idea and the feedback) behave as before; `Command(resume=None)` is never sent.
- AC9 Failures (rows 13, 14) show only fixed lines in chat and panel.
- AC10 Offline: with replay mode on and the network off, both demo runs reach Gate 2 and the report; the panel loads (no request to another host).
- AC11 Reopened completed run: idea, milestones, both text copies and the report are readable.
- AC12 Works in a normal browser window of 1280x800 on the 2017 MacBook: no horizontal scrolling in chat or panel (the diagram scales or scrolls inside its own box); a panel update takes under 1 second.
- AC13 Verdict wording: for all three verdicts the panel head equals `NoveltyAssessment.label`; "novel" appears in no UI string.
- AC14 `uv run just test` green. Security and logic assertions are not loosened. Assertions on wording changed by section 7 may be updated; list each one in the report.
- AC15 P2: the stepper matches the phase table for a run with two Gate 1 passes, one Gate 2 revision and a stop; SVG diagrams show the same nodes, edges, tags and labels as `DiagramSpec`.

## 12. Test ideas (all offline, no paid calls)

- `test_panel_model.py`: builders for every state of section 8 from contract factories; `to_props()` is JSON-serialisable, has `"v": 1`, respects the caps; property test (hypothesis is installed): arbitrary strings in every free-text field never raise and never exceed the caps; `panel_text` removes control, bidi and zero-width characters; the injection payloads of `test_safe_text.py` arrive unchanged as data in props.
- `test_panel_jsx_static.py`: forbidden-token scan of `ResearchPanel.jsx` (S2); the file imports only allowed modules; the file exists under `public/elements/` with the element name used in `panel_render`.
- `test_panel_render.py`: fake `PanelLayer`; every update has a new key, one element id per run; calls from worker threads and from the handler do not interleave (lock); a failing layer does not break the run.
- `test_phase_model.py` (P2): event sequences for the normal run, already done -> design anyway, refine after a verdict, Gate 2 revision, stop, replay miss, budget exhausted.
- `test_progress_order.py` extended: user view (no step rows; order idea, milestones, text copies, status, gate) and developer view (today's assertions).
- `test_safe_text.py` extended to the new and changed chat render points: milestones, gate messages, text copies.
- `test_gate1_model.py`, `test_card_model.py`: labels, title from typed values, parameter groups, range wording, unknown-field fallback, no regex in the user view.
- Wording guard: no fixed string in `app/` or the JSX file contains "novel"; the three verdict forms only.
- Manual, once per package: `uv run chainlit run tests/app/manual/panel_selftest_app.py` with the injection fixture (links, images, HTML, `javascript:`, bare URLs, e-mail, long strings): nothing clickable, nothing rendered as HTML, layout intact. Then the click-through of both demo runs in replay mode with the network off.

## 13. Do not touch

- `src/` completely: core, `contracts.py`, `events.py`, prompts, `report_markdown.py`.
- `config/`, `configs/`, `scripts/`, `benchmarks/`, `eval/`, `data/` (including `data/cache/llm_replay.sqlite3`), `runs/`, `.env`.
- `docs/handoff.md`, `docs/critic-checks.md`, `docs/autonomy.md`, `CLAUDE.md`.
- `.chainlit/config.toml` except the three keys in section 6. `public/theme.json`.
- `pyproject.toml` and `uv.lock`: no new dependency, no Node toolchain.
- Chris-owned wording: threat-model sketch text, `PARAM_NOTES`, verdict forms.
- No paid calls. No change that alters an LLM request.

## 14. Report back (max 15 lines per package)

Spike answers K1 to K7; what Chris will see; changed wording assertions; open questions; commit id; test count. Decisions go to `docs/decisions/stream-D.md`.

## 15. Open for Chris before kickoff

- Confirm or change A1 to A3.
- Confirm or edit the wording proposals in section 7 (labels, gate messages, milestones, the sentence above the parameter table).
- OK for the three `config.toml` keys and for setting the developer flag in the fixtures of the tests that pin step rows.
- P2 only: the exact idea strings of the two recorded demo runs for the starters.
