# Spec 2026-12-14 stream-d: planner wiring in the app + Gate 1 UI (queue item 5, part 1)

Precondition: the Experiment Card (specs 2026-12-12 / 2026-12-14 card) is merged; this task
connects it to a live planner run. Stream D owns `app/` and `tests/app/`.

## Goal
A Chainlit chat profile "Research planner" that takes an idea, runs the planner graph from core,
shows Gate 1, and at Gate 2 shows the Experiment Card via `card_render.ask_gate2`. The legacy Q&A
profile keeps working unchanged in this task (its removal is a later spec).

## Core API to use (read-only; do not edit core)
- `agent/planner/wiring.build_graph_deps(settings, sink, checkpoint_path, retrieval, sources=...)`
  -> `Wiring` (`.deps`, `.close()`); `agent/planner/builder.build_graph(deps)`,
  `builder.initial_state(settings, run_id=, idea=, budget_usd=None, demo_mode=False)`.
- The interrupt/resume loop as in `scripts/run_planner_e2e.py::run_graph`: `graph.invoke(state,
  config)`, then while `"__interrupt__" in result`: dispatch on `request.kind` ("gate1" ->
  Gate1Request, else Gate2Request) and resume with `Command(resume=decision)`. Never resume with
  None. An invalid resume re-interrupts with `request.error`: show it, ask again.
- `wiring.close()` in `finally`, always.
- The graph and SqliteSaver are synchronous: run `graph.invoke` off the event loop
  (`cl.make_async` or equivalent). The EventSink for this task may be minimal (log only, no
  per-step UI); progress events are the next spec.
- Checkpoints under `runs/app/<run_id>.checkpoints.sqlite` (the path comes from settings or a
  constant in app/; create the directory; never inside the repo's tracked files).

## Gate 1 UI
Render `Gate1Request` deterministically (same rules as the card: free LLM text only in escaped
Markdown via `escape_md`; no LLM in rendering):
- Plan: topic, sub-questions / search queries as in `ResearchPlan`, pivot number.
- After a verdict (`assessment` set): verdict label (`assessment.label`), closest work with quotes
  (reuse the card's evidence block code if it fits), "design anyway" meaning of continue.
- `pivots_left`; `error` banner.
- Actions: continue; refine (needs refined idea text OR edited plan; v1: refined idea text only,
  edited plan is out of scope; hidden with an explicit line when `pivots_left == 0`); stop.
  Build `Gate1Decision`; a validation error is shown and the question asked again.
- Pure parts in `app/gate1_model.py` (no chainlit/plotly import), Chainlit in a render module.

## Gate 2
`card_render.ask_gate2(request)` unchanged; this task only calls it from the loop.

## Run end
Show the final state: writer report if present (the report Markdown from core, escaped where it
contains free text as core already does), or the stop reason / error, friendly, no stack traces.
Cost line from the run's LLM calls if available in state.

## Do not touch
contracts.py, agent/, experiments/, tools/sources/, prompts, config/*.yaml, pyproject.toml,
docs/critic-checks.md, the legacy Q&A path's behaviour. If core is missing something the UI
needs (e.g. a public helper), stop and report the exact function you need (stream-a owns it).

## Tests (offline, no network, no LLM, no API key)
- Drive the loop with a fake compiled graph (or the real graph built with fake deps as in
  tests/planner fixtures, if that is cheap): first-pass Gate 1 continue -> Gate 2 approve -> end;
  refine path; stop at Gate 1; invalid resume shows error and re-asks; wiring.close() called on
  success and on exception.
- Gate 1 model: every field rendered; injection (Markdown/HTML/script in idea, plan text and
  quotes) renders literally; pivots_left == 0 hides refine with the explicit line.
- Architecture: pure modules import neither chainlit nor plotly; tests/test_architecture.py
  untouched.
- `uv run just test` green. Do not start the real app against OpenRouter (paid).

## Planned stop
Commits on stream-d, report max 15 lines: commits, test counts, decisions
(docs/decisions/stream-D.md), anything needed from core.
