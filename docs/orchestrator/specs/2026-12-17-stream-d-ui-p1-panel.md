# Spec: stream-d, UI redesign package P1: workspace panel (2026-12-17)

Source: docs/proposals/2026-12-17-ui-redesign-spec.md (approved by Chris). Sections 5, 6, 8, 9
and 13 are copied below in full, plus the P1 row of section 10 and the acceptance criteria.
P0 (wording, `developer` flag parameter, grouped parameters) is merged before this starts.

## Chris's decisions
- A1 to A3 confirmed: gate buttons stay in the chat (`cl.AskActionMessage`); step rows hidden by
  default, "Developer view" switch (`cl.ChatSettings` Switch + `@cl.on_settings_update`);
  diagrams stay Plotly in the chat in P1 (one short "Diagrams" message at Gate 2).
- Section 7 wording accepted. Assertions on changed wording may be updated (list each one,
  file::test, old -> new). Security and logic assertions are never loosened.
- Tests that pin step rows set the developer flag in their fixture; no assertion changed.
- For this task stream-d may create/edit `public/elements/ResearchPanel.jsx` (replaces the spike
  version; the spike app keeps working or its own copy is renamed) and edit `public/custom.css`
  and `chainlit.md`. Everything else in section 13 stays untouched.

## Spike results (Chris, Dec 17) and what they decide
- K1 NO: a second `set_elements` with a new key closes and reopens the panel; scroll position
  and selected tab are lost. Decision rule of section 4 applies: the panel is updated ONLY at
  run start (opens it), at gates (rows 4, 8, 10) and at run end (rows 12, 13, 14). Rows 5 and
  11 do not update the panel (their state shows in the status row; the next gate refreshes
  the panel). No live stepper (dropped from P2). Because every update remounts the element,
  the JSX must derive the selected tab from props (`selected_tab` set by the builder per
  section 8 rule "selected tab changes only when a new artefact arrives") and must not rely
  on local state surviving an update.
- K2: Tailwind utility classes are NOT applied; `rp-` classes in `public/custom.css` with theme
  variables (`hsl(var(--border))` etc.) work. Use only shadcn components from the allowed
  import list plus `rp-` classes. No Tailwind utility classes in the JSX.
- K3 YES: panel and AskActionMessage are usable at the same time; after the user closes the
  panel with X, the next `set_elements` with a new key reopens it. So every gate reopens the
  panel. (Note: after an AskActionMessage is answered, action buttons on OLDER messages are
  greyed out; irrelevant for P1, relevant for the P2 "Open panel" action.)
- K4: chat column 445 px at 1280x800 and 509 px at 1440x900 (history sidebar closed), i.e.
  above 420 px. Keep the default sidebar width (title "Research workspace", 40 %); do NOT use
  the "canvas" title.
- K5 YES (action callback runs while an AskActionMessage is pending), K7 YES (starters and
  welcome coexist): P2 only.
- K6: not checkable in the spike (no data layer/auth). Fix the spike's in-app K6 hint text to
  say "K6 is checked in the real app (reopen a completed thread from the history)". AC11 is
  checked in Chris's click-through.

## P1 scope (row of section 10)
| Package | Content | Estimate |
| --- | --- | --- |
| P1 | `panel_model`, `panel_render`, `ResearchPanel.jsx` with tabs Plan / Verdict / Experiment (diagrams still Plotly, sent in the chat as one short "Diagrams" message at Gate 2), text copies, short gate messages, milestones, quiet user view, developer switch, security tests, self-test app | 0.75 day |

Not in P1: phase_model / stepper (dropped), Report tab (P2), SVG diagrams (P2), "Open panel"
action (P2), starters (P2). Row 12 in P1: banner "Finished" only.

Orchestrator rulings:
- R1 Gate messages now use the full section 7 texts including the panel references; the full
  Markdown goes into the collapsed text-copy steps ("Research plan - text copy", "Experiment
  plan - text copy") that stay visible in the user view.
- R2 The idea text reaches the core unchanged; no change alters an LLM request. Panel and
  milestones are built only from typed contract objects / typed event fields already emitted.
  If a state needs a field core does not emit: STOP and report (no core change).
- R3 Every free-text value in props passes `panel_text()`; caps of S6; `"v": 1`.
- R4 A panel render failure is logged and never breaks the run or a gate.
- R5 From the P0 review: add an autolink-safe test for the developer-view output
  (`card_markdown(card, developer=True)`, `gate1_markdown(view, developer=True)`) before the
  switch is wired.

## Acceptance (spec section 11, P1-relevant)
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
- Tests per section 12: test_panel_model.py (incl. hypothesis property test), test_panel_jsx_static.py (S2 tokens, imports, file name), test_panel_render.py (new key per update, one element id per run, lock, failing layer), test_progress_order.py extended (user and developer view), test_safe_text.py extended (milestones, gate messages, text copies). Self-test app tests/app/manual/panel_selftest_app.py with the injection fixture.

## Report (max 15 lines)
Commits, test count, every updated wording assertion, decisions logged, what Chris will see
(3-5 lines), the self-test start command, open questions.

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

## 13. Do not touch

- `src/` completely: core, `contracts.py`, `events.py`, prompts, `report_markdown.py`.
- `config/`, `configs/`, `scripts/`, `benchmarks/`, `eval/`, `data/` (including `data/cache/llm_replay.sqlite3`), `runs/`, `.env`.
- `docs/handoff.md`, `docs/critic-checks.md`, `docs/autonomy.md`, `CLAUDE.md`.
- `.chainlit/config.toml` except the three keys in section 6. `public/theme.json`.
- `pyproject.toml` and `uv.lock`: no new dependency, no Node toolchain.
- Chris-owned wording: threat-model sketch text, `PARAM_NOTES`, verdict forms.
- No paid calls. No change that alters an LLM request.

