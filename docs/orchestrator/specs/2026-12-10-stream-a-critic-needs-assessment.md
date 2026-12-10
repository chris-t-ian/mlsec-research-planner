# Spec 2026-12-10 stream-a: critic without assessment raises (Chris decision)

Chris 2026-12-10: "disabled" does NOT cover a missing assessment. If no real path runs the critic
without a NoveltyAssessment (tests/invalid state only): critic node raises, no status.

Orchestrator route analysis (main 6a5713f): no real path.
- critic is reached only from designer (_after_designer, builder.py:49-51); designer_node raises
  without plan+assessment (nodes.py:659-661).
- Edges into designer: budget_design, from judge (_after_judge_design requires
  current_assessment), critic (_after_critic) and gate2 (_after_gate2). None of designer, critic,
  budget_design, gate2 writes `plans` or `assessment` (only planner/gate1 write plans, only judge
  writes assessment), so assessment_for(current_plan) stays non-None on every route to critic.

## Goal
critic_node: `if assessment is None: raise RuntimeError("critic_node needs an assessment")`
(same pattern as designer_node / missing design), before any check runs. Remove the
"disabled without an assessment" branch and docstring text; overclaim_status is then always set
by O3 (ok/failed/skipped_budget). Update tests that built a critic state without an assessment
(they move to the raise; name them). D-number with the route analysis above; amend D40.
Acceptance: `uv run just test` green, offline, no test weakened. Do not touch contracts.py,
prompts, settings.yaml, config.py, sources, experiments. One commit, report <= 8 lines.
