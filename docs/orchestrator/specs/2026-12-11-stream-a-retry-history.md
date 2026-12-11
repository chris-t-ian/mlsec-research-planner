# Spec 2026-12-11 stream-a: judge retry carries the previous answer (item 4) + 2 test follow-ups

Chris approved (2026-12-11): an optional, additive `history` argument in src/mlsec_planner/llm.py
(outside stream dirs; only this change). Interim J1 label (CheckName.QUOTE_MATCH) stays.

## 1. llm.py
`invoke_structured(schema, system, user, *, history: Sequence[BaseMessage] = ())` in the
StructuredLLM / HookableStructuredLLM protocols and ChatStructuredLLM: base messages become
[system, user, *history]; the parse-retry loop appends to that list as today. Default () keeps
every existing caller byte-identical (test that).

## 2. Guarded path + judge
- guarded_call / guarded_node_call: optional `history` passed through; the per-attempt budget check
  counts the history tokens.
- Judge retry messages: system | user (original judge_user) | AIMessage = rejected NoveltyOut as JSON
  (model_dump_json) | HumanMessage = judge_retry.md rendered with {problems} (spotlighted as today).
  judge_retry_message renders only the retry turn (no longer prefixed with the original user text).
- phase_estimate_usd("judge"): retry attempt's prompt tokens = first prompt + llm.max_tokens
  (bound on the assistant JSON) + retry turn.
- No judge-level retry when the first answer failed parsing (unchanged).
- Do not edit prompt files; Chris swaps judge_retry.md to the "(above)" version at merge.
  Tests must not depend on the shipped judge_retry text.

## 3. Test follow-ups from review 660fe0a..4361a99
(a) quote failure + dimension conflict in the same single retry (both problem lines present, one retry).
(b) replay_judge dry_run_lines(..., repeats=N): planned call count and worst-case total multiplied by N.

## Tests
Message order/roles on retry; assistant content = rejected answer JSON; default history unchanged
for other callers; budget check includes history tokens; phase estimate includes retry growth.
`uv run just test` green; never loosen a test. Report: commits, files, how to check, open issues.
