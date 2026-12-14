# Stream D decision log

One entry per decision: date, question, options, choice, reason. Decisions Chris made himself
are in `docs/orchestrator/specs/2026-12-14-stream-d-experiment-card-delegation.md` (D1 to D5).

## 2026-12-14 Experiment Card

### Module split
- Question: where do the card layers live?
- Options: everything in `app/render.py`; new modules.
- Choice: `card_model.py` and `card_diagram.py` (pure), `card_markdown.py` (pure, escaping),
  `card_figure.py` (plotly), `card_render.py` (chainlit). `render.py` is untouched.
- Reason: spec section 3 layers; markdown and figure stay testable without a Chainlit session;
  `render.py` is 1,100+ lines of legacy Q&A rendering.

### Check statuses of rows vs checks
- Question: how are the card's check rows derived for the quote_match row ids and for findings
  without a row id?
- Choice: `ROWS` in card_model holds the row ids per template (pinned by a test that parses
  `docs/critic-checks.md`). A finding without row id counts for its check and for every diagram
  node of that check, and is listed in the findings list; nothing is dropped.

### T1 comes from findings
- Question: derive T1 from `RUNNABLE` or from the critic findings?
- Choice: from findings only (D5). The MIA fixture carries the T1 finding the critic emits.

### Threat-model sketch edges
- Question: the spec names one edge ("released"); the sketch has five nodes.
- Choice: exactly one edge, as specified; no extra arrows (wording and structure are Chris-owned).

### Pipeline layout details not in the spec
- Run grid node: 192 x 64 at (960, 52); tags sit above top-row nodes and below second-row
  nodes so they never cross an edge; generator name is shown upper-case (TVAE, CTGAN); numbers
  use thousands separators.

### Parameter table
- The `hypothesis` and `experiment_id` base fields are rows too (iterating `model_fields`).
- `PARAM_NOTES["mia_gen_lra"]` copies the six field comments of `MIAGenLRAConfig`; a test
  compares them with the source lines. `generator_epochs` has no comment: empty cell.
- Check column: `FIELD_CHECKS` maps seeds, generator_epochs, n_members (budget), n_synthetic (N3),
  n_target_* (N2), baselines (baseline). The mapping is mine, not from the spec.

### Gate 2 wiring
- Not wired into `app/main.py`: the live app runs the legacy Q&A agent and never builds a
  `Gate2Request`; the planner graph (`agent/planner/builder.py`) has no UI entry point yet.
  `card_render.ask_gate2(request) -> Gate2Decision` is ready; wiring needs a Chainlit handler that
  runs the planner graph and resumes `Command(resume=decision)` (outside the scope of this task).

## 2026-12-14 Review fixes (after 917d7b2)

- 917d7b2 reason corrected: the first `test_card_render.py` had no Chainlit context (cl.Plotly
  needs one), which is the failure that mattered; the `os.environ` save/restore added there
  did nothing (chainlit is already imported at collection by other test modules and
  `load_dotenv` does not override). The fix is `init_http_context()`; the env restore was removed.
  The transient failure of `test_openalex_without_key_records_unauthenticated` seen in between
  was not reproducible in isolation; if it returns, it belongs to the sources stream.
- `cell()`: pipes are escaped after `escape_md`, counting the preceding backslashes, so an
  already escaped pipe is not doubled (a leading `|` no longer adds a table column).
- Revise at `revisions_left == 0`: the action is omitted (cl.Action has no disabled state) and
  the card shows "Send back to designer: not available, no revisions left".
- `FIELD_CHECKS`: C1 (estimate missing, fires on every card) is shown on the compute row only.
  `generator_epochs` and `n_members` carry C2/C3; `n_members` also carries N3.
- `not_run` has its own rank (above pass, below warning), so `check_status["overclaiming"]`
  is "not_run", never "pass", when O3 did not run and O1/O2 are clean.
