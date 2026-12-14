# Spec 2026-12-14 stream-d: planner progress events in the UI (queue item 5, part 2)

Base: main a3d63de (planner profile, Gate 1, card, run end merged). Stream D owns `app/`, `tests/app/`.

## Goal
Replace `app/planner_run.LogSink` in the planner profile by a sink that shows the run's progress as
Chainlit steps, so a user (and the walkthrough) can follow Planner -> Gate 1 -> literature rounds
(workers, sources, papers) -> merge -> judge context -> judge -> budget checks -> designer -> critic ->
Gate 2 -> writer.

## Facts (read the code, do not change it)
- Core reports only through `events.EventSink`: `step_started(step_id, name, input)`,
  `step_finished(step_id, output, metadata)`, `tool_result(name, args, result)` (also `token`,
  `answer_ready` from the legacy path). Planner emitters: agent/planner/nodes.py (about 9
  step_started, 15 step_finished, 1 tool_result) and builder.py. Inventory every step_id and the
  keys of `output` / `metadata` per step from the code; put the inventory into the decision log.
- The graph runs in a worker thread (`cl.make_async`); UI updates must be scheduled on the Chainlit
  loop with `cl.run_sync`, as the legacy `app/render.py::ChainlitSink` does (reuse its pattern,
  not its Q&A-specific parts).

## Design
- Pure mapping in `app/progress_model.py` (no chainlit/plotly import): step_id -> display name,
  parent/child grouping (e.g. workers and tool calls under their literature round), and a
  whitelist of fields shown per step: counts, ids of sources, papers/passages counts, round,
  pivot, revision, budget numbers (estimate, remaining, fits), status/reason enums, cost. Unknown
  step ids: shown with the raw id as name and no payload (never dropped, never crash).
- Free text never shown raw. Worker tool args (search queries are LLM text) and error messages:
  only through `escape_md`, truncated (fixed limit, e.g. 200 chars). Retrieved paper text and
  passages are never shown in steps. No API keys, URLs with query params, or stack traces
  (errors: type + friendly message only).
- Chainlit layer in a render module: `cl.Step` per step_started, closed on step_finished; a step
  that never finishes (exception, stop) is closed with status "stopped" when the run ends.
- Gate 1 / Gate 2 interrupts close the open steps cleanly before the gate UI is shown.
- Thread safety: the sink may be called from the worker thread; no shared mutable state across
  chat sessions; one sink per run.

## Do not touch
contracts.py, agent/, experiments/, tools/sources/, events.py, prompts, config/*.yaml,
pyproject.toml, the legacy Q&A path's behaviour (ChainlitSink stays as is). If core does not
emit something the UI needs, stop and report the exact event/field (stream-a owns it).

## Tests (offline)
- progress_model: every step_id in the inventory maps to a name; whitelist enforced (a payload
  with extra keys, retrieved text, an api_key=... string or a traceback shows none of it);
  injection (Markdown/HTML/script in a query) renders literally; truncation; unknown step id.
- Sink with a fake Chainlit layer: start/finish pairing, nesting, unfinished steps closed at run
  end and before a gate, calls from a non-loop thread are scheduled (fake run_sync).
- Drive the real graph with fake deps if cheap (as tests/planner fixtures do) and assert the
  sequence of displayed steps for one run up to Gate 1.
- Pure-module import test extended to the new pure module. Restore global logging state (the
  tests/app conftest guard already does). `uv run just test` green.

## Planned stop
Commits on stream-d, report max 15 lines: commits, tests, decisions (incl. the step inventory),
anything needed from core.
