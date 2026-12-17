# Spec: stream-d, P2 item 3: progress cards in the chat (2026-12-17)

Base: main 678ff7d (P1, stepper, citations merged). Chris approved the proposal below on Dec 17
with one change: the search card title must not contain the verdict. Sections 9, 11 and 13 of the
redesign spec are copied below in full. Same permissions as P1. Display-only: the idea text
reaches the core unchanged; no change alters an LLM request or a gate decision path. Cut-off:
merged by Dec 19 evening or dropped.

## Approved proposal (Chris, Dec 17; verbatim except the search title)
Today dev-01 shows about 14 separate rows in the chat. Instead, each stretch between two
decisions becomes one collapsible row (a "progress card"):

```
You: Does a local likelihood-ratio ...
> Plan ready                                  <- collapsed card (inside: done lines + text copy)
  Your research plan is ready ... [Start the search] [Refine] [Stop]
  Selected: Start the search
v Searching literature ... round 2 of 3       <- open and live while running
     done Plan approved
     now  Searching literature: round 2 of 3
```
after the stretch finishes:
```
> Literature search - 3 rounds - 112 papers   <- NO verdict in this title (Chris)
  Verdict: Already done. ... [Design anyway] [Refine] [Stop]
```
- While it runs: the card is open. It shows a done mark for completed steps and the current
  activity (the line the "Status" row shows today), which replaces today's separate status row.
- When a gate arrives: the card closes; its title becomes the one-line summary. The milestones
  and the text copy (plan, verdict or experiment plan) sit collapsed inside the card. Below it
  come the gate message and buttons (gate buttons stay in the chat, A1).
- Result: dev-01 about 9 short rows (idea, cards, gates, report). The panel stepper shows the
  overall picture.
- Reopened chats (AC11): everything is still there, inside the cards.
- Limits: "Selected: ..." under the buttons is built into Chainlit and stays. Card titles may
  contain only letters, digits, spaces, `.`, `_` and `-` (Chainlit avatar rule), so summaries
  use hyphens.

## Orchestrator rulings
R1 Card titles (examples; exact wording yours, Title rule above, no "novel", no verdict in the
   search title): "Plan ready", "Literature search - 3 rounds - 112 papers",
   "Verdict - partially done" is NOT allowed in the search card; the verdict appears in the gate
   message only (and may be in a dedicated verdict card title only if the verdict is its own
   stretch; prefer not). "Experiment design - critic 2 rounds", "Report ready". Stopped /
   timeout / error: the open card closes with an honest title ("Stopped", "Timed out",
   "Something went wrong") - never "done/Finished" for a non-completed run (keep 9ec0ef0
   behaviour and its tests).
R2 Developer view (settings switch): the detailed step rows stay available exactly as today,
   nested inside the card (or as today if nesting is impossible); tests that pin step rows keep
   setting the developer flag in their fixture, no assertion changed.
R3 Order: a gate/verdict/card/report message always appears below the card that led to it
   (no regression of the Dec 16 ordering fix).
R4 Show panel action: stays where it is today (newest message only via remove_actions).
R5 Card updates are coalesced like the panel (no update storm; at most about 1 per second while
   running), and a failure to update a card never breaks the run (same isolation as R4 in P1).
R6 First do a 15-minute feasibility check in Chainlit 2.12.0 (cl.Step open/collapsed control,
   updating name/output of a sent step, nesting messages or text copies inside a step,
   persistence in history). If the card cannot be closed/renamed at the gate or the text copy
   cannot live inside it, STOP and report with the closest feasible variant (do not build it).
R7 Stop rule: if a card needs an event field core does not emit, or anything under src/,
   config/, contracts.py or .chainlit/ would have to change: STOP and report.

## Tests
Pure model for card state (titles, lines, transitions incl. stop/timeout/error, multiple
Gate 1 rounds in dev-01) with table tests; render tests with fakes; wording guard (no
"novel", Title rule); existing ordering, AC11 and developer-view tests stay green unchanged.
Full `uv run just test` once per commit; commit only when green. No server needed; the
orchestrator does the browser check.

## Report (max 12 lines)
Commits, test count, feasibility result (R6), changed assertions (each), open issues.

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

## 13. Do not touch

- `src/` completely: core, `contracts.py`, `events.py`, prompts, `report_markdown.py`.
- `config/`, `configs/`, `scripts/`, `benchmarks/`, `eval/`, `data/` (including `data/cache/llm_replay.sqlite3`), `runs/`, `.env`.
- `docs/handoff.md`, `docs/critic-checks.md`, `docs/autonomy.md`, `CLAUDE.md`.
- `.chainlit/config.toml` except the three keys in section 6. `public/theme.json`.
- `pyproject.toml` and `uv.lock`: no new dependency, no Node toolchain.
- Chris-owned wording: threat-model sketch text, `PARAM_NOTES`, verdict forms.
- No paid calls. No change that alters an LLM request.

