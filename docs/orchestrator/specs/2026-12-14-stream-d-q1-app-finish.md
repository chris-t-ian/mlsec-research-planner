# Spec 2026-12-14 stream-d: finish Q1 app part (free)

State: your c044984 was rebased onto main as 01d22fd (review FIX FIRST, test gaps). Main now has
stream-a's Q1 core (92b02c9): escape_md in agent/planner/report_markdown.py inserts U+2060 so
Chainlit 2.12's frontend autolinks (applied after escape removal) cannot match URLs, www. and
e-mails; test helper agent/planner/autolink_check.autolinks(markdown) simulates that frontend
step (tests only; superset oracle: [] means nothing is linked); idea guard
agent/planner/idea_guard.prepare_idea(idea, settings) / IdeaRejected(.reason).
Your tests treated `https\://` as safe: it is NOT (Chainlit removes the escape, then autolinks).

Do:
1. Every app render point of LLM or retrieved text uses the core escape (import from
   report_markdown; remove app-local copies of escape_md if they duplicate it, or make them call
   the core one). sanitize_text keeps its own rules but its output must also be autolink-safe.
2. tests/app/test_safe_text.py: per render point, assert autolinks(rendered) == [] for EVIL; add
   to EVIL the reference-style link and angle autolink, an e-mail, www., "€https://..", and put
   EVIL into the review's missing fields: Gate 1 sub-question question / search queries /
   rationale / verdict label / confidence; card title, lead and parameter-table cells (pipe path).
   Remove the unused SimpleNamespace import.
3. Idea check: switch app/idea_check.py to prepare_idea (one call site). Also run the Gate 1
   refined idea (gate1_render.py ~58) and the Gate 2 feedback (card_render.py ~80) through it
   (or the same validation) before they reach core; friendly message on rejection.
4. Keep test_injection_renders_literally and all existing assertions unchanged; if the core
   escape change makes an existing app test's exact-string assertion fail, stop rule (d) and
   report the assertion (do not edit it).
Acceptance: `uv run just test` green; report max 8 lines.
