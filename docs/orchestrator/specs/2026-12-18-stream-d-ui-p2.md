# Spec: stream-d, UI redesign package P2 (2026-12-17; base main e1078b6; delivered item by item, item 1 first)

Source: docs/proposals/2026-12-17-ui-redesign-spec.md. Sections 5, 6, 8, 9 and 13 copied below
in full, plus the P2 row of section 10 and AC15. Base: main with P1, polish, fix-2, fix-3
(panel element `display="side"`, name "Workspace") merged.

## Changed facts since the P1 spec
- K1 is resolved: with the panel element as `display="side"` (fix-3) updates are in place, no
  close/reopen (browser-verified by the orchestrator, Playwright WS+DOM trace). The decision
  rule of section 4 no longer applies: Chris put the live stepper back, as the FIRST P2 item.
- The "Open panel" action is already done ("Show panel", newest message only).
- Panel updates keep `PANEL_MIN_GAP_S` throttling (currently 1.2 s); live stepper updates must
  coalesce (send only the newest view after the gap), never queue up.

## Items, in this order (Chris); whatever is not merged on Dec 19 evening is dropped
1. Live stepper: `app/phase_model.py` (pure) with `PHASES` and `PhaseTracker` per section 6
   (phase table, fixed labels, typed notes "round 2 of 3", "3 rounds, 27 papers",
   "refinement 1 of 2", "revision 1 of 2"); fed by the ProgressSink phase callback (event kind,
   step_id, output, metadata) and the gate/run signals; panel header shows the stepper
   (section 5); updates from worker threads go through the same controller (lock, R4,
   coalescing). Tests per section 12 `test_phase_model.py` (normal run, already done -> design
   anyway, refine after a verdict, Gate 2 revision, stop, replay miss, budget exhausted) and
   AC15 (stepper matches the phase table for two Gate 1 passes, one Gate 2 revision and a
   stop). Stop and report if a phase needs an event field core does not emit.
2. Report tab (section 5): final status line, cost and number of LLM calls from typed values of
   the final state, "The full report is in the chat."; demo: "(recorded run)" after the cost.
3. SVG diagrams in the Experiment tab from the typed `DiagramSpec` (S5: typed values and static
   wording only; same nodes, edges, tags and labels as `DiagramSpec`, AC15); the chat keeps the
   Plotly "Diagrams" message only in developer view or drops it (decide, log). Diagram scales or
   scrolls inside its own box (AC12). SVG built in JSX from props (no innerHTML, no <img>).
4. Demo starters (`@cl.set_starters`, replay mode only): the exact idea strings come from Chris
   (replay keys depend on them). K7: starters and welcome message coexist.

Rules: as P1 (security section 9, section 13, the idea text reaches the core unchanged, no
change alters an LLM request, reviewer per package; orchestrator browser check after merge).

## AC15
- AC15 P2: the stepper matches the phase table for a run with two Gate 1 passes, one Gate 2 revision and a stop; SVG diagrams show the same nodes, edges, tags and labels as `DiagramSpec`.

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

