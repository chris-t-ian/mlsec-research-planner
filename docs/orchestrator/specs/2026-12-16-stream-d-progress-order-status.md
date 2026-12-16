# Spec: stream-d, progress in time order, collapsed, with a live status line (2026-12-16)

## Problem (Chris's click-through)
Messages (gates, verdict, card, report) hang under the `on_message` run step near the top of the
page; progress steps are top-level (parentId NULL) and get appended at the bottom. So the second
Gate 1 (verdict + buttons) appeared far above ~100 step rows and looked like a hang. The UI also
reads as if the top elements are final while work continues below.

## Goal
1. Everything in time order: a gate/verdict/card/report message always appears below the
   progress that led to it, at the bottom of the chat.
2. Progress is compact: steps of a phase are collapsed (one summary row per phase, e.g.
   "Literature search: 3 rounds, 27 papers"), details on expand.
3. One live status element at the bottom while the graph runs, with motion (Chainlit's running
   loader, a TaskList with a running task, or equivalent) and the current activity in plain
   words, e.g. "Searching literature: round 2 of 3, worker q2" / "Judging novelty" /
   "Designing the experiment" / "Checking the design". It disappears or shows "Waiting for your
   decision" at a gate, and a final state at run end.

## Constraints
- app/ only; core reports through EventSink events as today (no core change; if an activity
  needs a field the events do not carry, stop and report).
- Status text only from typed event fields and fixed strings, through the existing sanitiser.
- No regression of: redaction, replay-miss lines, demo badge, recording check, gate timeouts,
  escaping/autolink tests, read-only reopened threads.
- Keep the step names regex-safe for avatars (`^[a-zA-Z0-9_ .-]+$`, Chainlit get_avatar): e.g.
  "Budget check - literature" instead of "Budget check (literature)".

## Acceptance
- Tests (offline, real render path, lowest Chainlit layer faked): order of sent items for a
  run with two Gate 1s and Gate 2 shows every gate message after the steps that precede it and
  with the same parent as the steps (or both top-level); status element updated per phase and
  finalised at gates and run end; step names match the avatar regex.
- `uv run just test` green, no assertion loosened, decision log entry.
- Report: what Chris will see (3-5 lines), commit id, test count.

## Do not touch
src/, config/, .chainlit/config.toml (report needed changes), scripts/, benchmarks/, .env,
data/cache. No paid calls.
