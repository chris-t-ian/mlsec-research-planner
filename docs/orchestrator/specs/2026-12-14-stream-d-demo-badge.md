# Spec 2026-12-14 stream-d: demo mode in the UI (free)

Chris chose demo mode (a): LLM record/replay cache (merged, dba7f97). Setting llm.replay_mode
("off" | "record" | "replay"); sources.demo_mode serves cached source responses. In replay a
step that was not recorded raises ReplayMissError (llm.py; GuardedReplayMissError inside
guarded planner calls), text "This step was not recorded for demo mode."

Do:
1. Badge: when llm.replay_mode == "replay", the welcome message and the run header say that
   this is a recorded demo run (replayed answers, no live model calls). When "record", say that
   this run is being recorded. Nothing when "off". Neutral wording, no walkthrough story.
2. Miss message: when a run ends because of a replay miss (node FAILED with a replay miss, or
   ReplayMissError reaching the app), the run-end line says the step was not recorded for demo
   mode and suggests choosing the recorded path (e.g. the gate decision that was recorded). No
   stack trace, key or prompt text. Detect by type (isinstance on the exception or the
   status/reason core exposes), not by string matching, if core exposes it; if core does not
   expose the reason to the app, stop rule (c) and report what is needed.
3. Mismatch warning: replay with sources.demo_mode false (live sources), or record with
   sources.demo_mode true, is likely a mistake: show one warning line at chat start.
4. Tests in tests/app/ for all three, offline.

Do not: touch src/, settings, prompts, the 8 HELD security tests. Never read .env; do not start
the app against OpenRouter.
Acceptance: `uv run just test` green; report max 8 lines.
