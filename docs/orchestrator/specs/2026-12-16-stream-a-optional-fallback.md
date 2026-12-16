# Spec: stream-a, fallback model optional (2026-12-16)

## Goal
`models.fallback` can be absent: no fallback model is built, the UI offers main (+ selectable)
only. Then the orchestrator removes the blocked `openai/gpt-oss-120b` from config/settings.yaml.

## Chris's decision (2026-12-16, option 1a)
Make the field optional; the two tests that read the real config's fallback
(tests/test_core_skeleton.py::test_get_chat_model_uses_openrouter_with_fallback,
tests/planner/test_prompts_and_factories.py::test_factories_add_fallback_when_enabled) get an
explicit test fallback model in their own settings copy. Their assertions stay as they are;
only their input changes. One-task exception: you may edit src/mlsec_planner/config.py,
src/mlsec_planner/llm.py and those two tests (ends with the merge).

## Task
1. config.py ModelsConfig: `fallback: str | None = None`; configured_ids() and choices() skip
   None; price check unchanged for configured IDs.
2. llm.py: no `with_fallbacks` when fallback is None (same as fallback == model today), in every
   factory that adds a fallback (get_chat_model, get_tool_calling_llm, any other).
3. agent/planner/llm_client.py:195-201 (use_fallback_model off -> copy with fallback=model):
   switch to fallback=None if that is clearer; behaviour unchanged.
4. The two tests: build a settings copy with fallback = a test model ID that has a price entry
   (e.g. add a price for "test/fallback-model" in the copy), assertions unchanged.
5. New tests: fallback None -> no RunnableWithFallbacks in each factory; choices() == [main,
   *selectable]; a Settings built from config/settings.yaml WITHOUT the fallback key loads (use
   a temp copy of the yaml, do not edit the real file).
6. Grep app/ and scripts/ for `.fallback` uses that assume str and report them (do not edit
   app/ or scripts/ except if a script crashes on None; then report first).

## Acceptance
`uv run just test` green; no assertion loosened; decision log entry in docs/decisions/stream-A.md.

## Do not touch
config/*.yaml (orchestrator removes the key after the merge), contracts.py, prompts, app/,
benchmarks/, .env, CLAUDE.md, docs/autonomy.md, docs/handoff.md, .claude/. No paid runs.

## Planned stop
After acceptance, or when another file outside the exception is needed: stop and report.
