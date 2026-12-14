# Spec 2026-12-14 stream-a: signal a replay miss to the app via EventSink (free, no contracts change)

Problem (stream-d 876c5b4): in demo replay, a node whose LLM call has no recording fails inside
guarded_node_call (agent/planner/llm_client.py ~line 461): GuardedReplayMissError is caught as
GuardedLLMCallError, the node returns status FAILED, and the app cannot tell a replay miss from
any other failure. stream-d proposed a contracts field; the orchestrator prefers the existing
event channel (CLAUDE.md: core reports progress only through EventSink; step_finished already
takes metadata: dict).

Do:
- When a node fails because of GuardedReplayMissError (structured path guarded_node_call and
  every other planner path that turns a guarded LLM failure into FAILED, incl. the worker
  tool-calling loop), the node's step_finished event carries metadata {"failure":
  "replay_miss"} (merge with existing metadata keys; do not emit an extra or duplicate
  step_finished). Other failures: {"failure": "llm_error"} or unchanged; decide and log.
- If a node has no sink at the failure point, thread it via the existing Deps (no globals).
- Expose the key and value as module constants the app can import (e.g. in events.py or
  agent/planner/llm_client.py), no chainlit import.
- Tests (offline, RecordingSink): a replay miss in a structured node and in a worker yields
  exactly one step_finished with failure=replay_miss and status FAILED; a normal LLMCallError
  does not carry replay_miss; budget exhaustion unchanged.
Do not: contracts.py, prompts, settings, app/.
Acceptance: `uv run just test` green; report max 6 lines incl. the constant names.
