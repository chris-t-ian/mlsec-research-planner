# Spec 2026-12-09 stream-a: Gate 2 + routers (A2.1 Part 1, unblocked by contracts 1.0.2)

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-A, branch stream-a, rebased onto main
(contracts 1.0.2: `Gate2Request.error: str | None`, max 500).

## Behaviour (unchanged from the A2.1 spec, Part 1)
- `gate2_node` (nodes.py): `interrupt()` with a `Gate2Request` (assessment, design, critic,
  revisions_left = MAX_REVISIONS - revisions, error), resume with a `Gate2Decision`.
  "revise" increments `revisions` (never above MAX_REVISIONS); with 0 revisions left a revise is
  rejected by re-interrupting with `error` set (field names and messages only, never submitted
  values; same rule as Gate 1). "stop" sets STOPPED_BY_USER. Invalid resume values, including
  None, re-interrupt with an error like Gate 1.
- `after_critic` and `after_gate2` (routing.py) as documented in their docstrings.
- Graph: with `planner.design_enabled` on, designer -> (critic not implemented yet: STOP if the
  graph cannot be wired without a critic node; otherwise wire designer -> gate2 directly, with a
  critic report of zero findings built in code and a `warnings` entry "critic not implemented"
  shown at Gate 2) -> after_gate2 -> designer | writer. With the flag off: graph unchanged.
  Log the interim wiring choice (D-number); A2.4 inserts the critic later.
- Gate 2 tests like Gate 1's: SQLite checkpointer, LANGGRAPH_STRICT_MSGPACK=true, resume with
  approve / revise (with feedback) / stop / invalid / None / revise at 0 left; revise loops back
  to the designer with the feedback (spotlighted) and stops after MAX_REVISIONS.
- Remove strict xfails only for implemented behaviour.

## Acceptance
`uv run just test` green; no test weakened; offline; decision logged.

## Do not touch
contracts.py, prompt files, tools/sources/, experiments/, retrieval/, benchmarks/, CLAUDE.md,
docs/handoff.md, settings.yaml, config.py, model IDs/prices, pyproject.toml/uv.lock. No paid calls.

## Planned stop
One commit (two if routers are separate), green: report (max 15 lines).
