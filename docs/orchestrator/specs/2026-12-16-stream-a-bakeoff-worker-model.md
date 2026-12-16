# Spec: stream-a, bake-off candidate actually used as the worker model (2026-12-16)

## Goal
`tool_client(..., model=X)` builds the worker runnable on X, not on models.main. Chris chose
option a: fix + test, no bake-off rerun, main stays frozen.

## Bug (verified by the reviewer and the orchestrator)
src/mlsec_planner/agent/planner/llm_client.py tool_client: `model = model or getattr(...)` is
used for the price (ToolLLMClientDeps.from_settings) but not passed to get_tool_calling_llm, so
the primary is always models.main. Introduced in ef555ad (Dec 9, bake-off script). Before
today's optional-fallback change the candidate became the fallback via _fallback_settings.
tests/planner/test_bakeoff_script.py::test_model_override_affects_only_workers checks only
`.model` / `.price` (the labels), never the model inside the runnable.

## Task
1. Pass `model=model` to get_tool_calling_llm in tool_client (check get_tool_calling_llm's
   signature; it takes `model`). No fallback change.
2. Test (fails before the fix): with a candidate, the ChatOpenAI inside the worker runnable has
   model_name == candidate; without a candidate it is models.main. Inspect the real runnable,
   not deps.model. Add the same runnable-level assertion to the bake-off wiring test
   (new assertion lines only, existing ones unchanged).
3. Grep for other places where a model override sets a label/price but not the runnable
   (structured_client has no override today; scripts/replay_judge.py and replay_critic_o3.py swap
   via settings copies): report findings, fix only inside agent/.
4. Decision log entry in docs/decisions/stream-A.md (bug, cause, which past runs it affected:
   the Dec 10 bake-off and its rerun).

## Acceptance
`uv run just test` green; no assertion loosened.

## Do not touch
llm.py, config.py, contracts.py, prompts, config/*.yaml, scripts/ (report if needed), app/,
benchmarks/, .env, CLAUDE.md, docs/autonomy.md, docs/handoff.md, .claude/. No paid runs.

## Planned stop
After acceptance, or if a file outside agent/ and tests/ is needed: stop and report.
