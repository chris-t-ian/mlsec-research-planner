# Delegation 2026-12-14 stream-d: Experiment Card (v1)

Base spec: `docs/orchestrator/specs/2026-12-12-stream-d-experiment-card.md` (read it in full; it
is the task). This file records Chris's decisions and what changed since the spec was written.
Where they differ, this file wins.

## Decisions (Chris, 2026-12-14)
- D1: contracts v1.0.6 is on main (80e790e). `MIAGenLRAConfig.RUNNABLE` is False, so every MIA
  card shows the banner "Plan only. Template is not runnable, nothing was executed." and the
  T1 row is "warning". No template is runnable.
- New constant `contracts.ADULT_N_RECORDS = 48_842`: use it for the dataset node ("48,842
  records"). Do not hard-code the number.
- D2: rendering backend is Plotly (`cl.Plotly` from a figure built from `DiagramSpec`). No
  CustomElement / SVG spike.
- D3: `PARAM_NOTES["mia_gen_lra"]` takes the per-field comments in `MIAGenLRAConfig` in
  contracts.py as written (copy the text; do not paraphrase or add claims). Fields without a
  comment get an empty cell. Other templates: no entries in v1.
- D4: threat-model wording exactly as in section 7 of the base spec.
- D5: no `checks_run` field; derive statuses from the applicability table (base spec section 4).

## Scope reminders
- Owns `app/` and its tests (tests for app code go under `tests/app/`, create it if missing).
  Never edit `agent/`, `experiments/`, `tools/sources/`, `contracts.py`, prompts,
  `config/*.yaml`, `docs/critic-checks.md`, `pyproject.toml`.
- `app/card_model.py` and `app/card_diagram.py` import neither chainlit nor plotly. Core
  (`src/mlsec_planner/`) never imports chainlit; tests/test_architecture.py stays intact.
- Do not wire the card into a live graph run in this task if that needs changes outside `app/`.
  Rendering a `Gate2Request` plus the Gate 2 action handling (base spec section 8) is the scope.
  If the existing app/main.py cannot reach a `Gate2Request` without changes in core, stop at the
  rendering functions plus tests and report what wiring is missing.
- If the card needs a contract field that does not exist: stop and report the exact field.
- `escape_md` from `agent/planner/report_markdown.py` may be imported (read-only use).
- No network, no LLM, no paid call. Fixtures from `configs/examples/mia_tvae_cpu.yaml` and
  `tests/contract_factories.py`.
- Decisions: `docs/decisions/stream-D.md` (create it; date, question, options, choice, reason).

## Acceptance
Base spec section 9, plus: the dataset node uses `ADULT_N_RECORDS`; the MIA fixture card shows
the "Plan only" banner and T1 as warning. `uv run just test` green in the worktree.

## Planned stop
After the card (model, diagram spec, Plotly rendering, Gate 2 actions) and its tests are
committed on stream-d. Report at most 15 lines: commits, test counts, decisions (pointer),
open questions (contract field missing, wiring outside app/).
