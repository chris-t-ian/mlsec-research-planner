# Spec 2026-12-14 stream-a: LLM record/replay cache for offline demo mode (free; no paid run)

Chris decided 2026-12-14: demo mode option (a), a record/replay cache of LLM responses in core.
CLAUDE.md: "Demo mode serves cached responses only and must work fully offline." Today only the
source HTTP layer has a demo mode (sources.demo_mode); every LLM call still goes to OpenRouter.

## Goal
Three modes for LLM calls, chosen by one setting (new field in config.py, default `off`):
- `off`: today's behaviour, nothing stored.
- `record`: real call; on success store the raw model response.
- `replay`: never touches the network. Hit: return the stored response. Miss: typed error
  (subclass of LLMCallError or a new typed error) whose user-facing text is friendly, names no
  key, prompt or stack trace ("This step was not recorded for demo mode.").

## Design constraints
- Seam: wrap the LangChain chat model / Runnable used inside ChatStructuredLLM and
  ChatToolCallingLLM (src/mlsec_planner/llm.py), or the factory in
  src/mlsec_planner/agent/planner/llm_client.py, so every planner role (planner, worker, judge,
  designer, critic incl. O3, writer) and the fallback model go through it. No change to node
  logic, prompts, contracts or the graph. Injected via the existing Settings/*Deps path; no
  module-level globals or LangChain global set_llm_cache.
- Key: sha256 over a canonical JSON of: model ID actually called, the full message list
  (role + content + tool calls), bound tools / structured-output schema (name + JSON schema),
  relevant call params (temperature etc.), and CONTRACTS_VERSION. Different input -> miss, never
  a wrong hit. Retries and parse-feedback turns key on their own messages, so a recorded parse
  retry replays exactly.
- Store: SQLite under paths.cache_dir (separate file, e.g. llm_replay.sqlite3), one row per key:
  serialized AIMessage (content, tool_calls, usage/response metadata needed by the budget guard
  and usage_from_message), model ID, created_at. Never store the API key or request headers.
  Write is atomic; concurrent workers (Send fan-out, threads) safe.
- Budget guard: in replay the call costs nothing. Decide and test how recorded usage is
  reported (recommended: replay reports usage 0 / cost 0 so the guard never stops a demo run;
  the recorded usage stays in the row for inspection). Do not weaken the guard in off/record.
- Replay is offline: assert in a test that no HTTP request is made (no ChatOpenAI network call;
  the client may still be constructed if that needs no key, or build none in replay). If the
  key is missing in replay mode, startup must not fail because of it.
- Determinism: the planner must ask the same messages in replay as in record. If any input
  includes a timestamp, run id, random id or set ordering, find it (list every case in the
  decision log) and report; fix only inside stream-a's scope, otherwise stop rule (c).
- A script scripts/llm_cache_info.py (read-only): list entries per model / role, count, total
  recorded usage; no prompt text printed by default.

## Out of scope
Recording runs (paid, need Chris's go; the orchestrator runs them later); app/ (stream-d adds
the demo badge and miss message after this merges); settings.yaml (shared: the orchestrator adds
the key on main at merge; your config.py field needs a default); source HTTP cache.

## Tests (offline, fakes only)
Record then replay returns identical structured output and tool calls for each LLM kind;
miss raises the typed error with a friendly message; any change in model / messages / schema /
contract version misses; replay makes no network call; concurrent record writes; budget-guard
behaviour in replay; off mode stores nothing; key and headers never in the DB.

## Acceptance
`uv run just test` green; decision log in docs/decisions/stream-A.md (mode setting name, key
fields, usage in replay, determinism findings); report max 10 lines with the exact setting name
and values the orchestrator must add to config/settings.yaml.
