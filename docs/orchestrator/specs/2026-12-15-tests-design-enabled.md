# Spec 2026-12-15 stream-a + stream-d: tests independent of planner.design_enabled

Main is red since c2c5c29 (Chris set planner.design_enabled: true): 13 failed, 1915 passed.
Cause: tests build the graph with hand-made BudgetGuardDeps from the real settings;
builder.py:93 raises "planner.design_enabled needs BudgetGuardDeps.designer_llm". Production
wiring (wiring.py:160) passes designer_llm, so the product is fine; the tests depend on
config/settings.yaml.

Failing: tests/planner/test_budget_guard_phases.py (1), test_gate1_graph.py (4),
test_literature.py (1), test_saturation_loop.py (6) [stream-a]; tests/app/test_progress_render.py
::test_real_graph_up_to_gate_1_shows_planner_then_gate [stream-d].

Rules: do not delete, skip, xfail or loosen any assertion. Do not edit config/settings.yaml,
contracts.py or prompts.

Fix: each failing test states the design flag it needs instead of inheriting it from
settings.yaml. Tests about Gate 1, literature, saturation and budget phases before design pin
design_enabled=False on their Settings copy (model_copy, as other tests do). If a test's
purpose includes the path after the judge (e.g. planner_to_writer_end_to_end), prefer giving
it a fake designer_llm and keep design_enabled=True, if that is a small change; otherwise pin
False and say so in the decision log. Add one test (stream-a) that settings.yaml as committed
(design_enabled true) builds a graph through the real wiring with fake LLM clients, so the
production path is covered.

Done = the named tests green in the worktree and the full suite green; report in <= 10 lines.
