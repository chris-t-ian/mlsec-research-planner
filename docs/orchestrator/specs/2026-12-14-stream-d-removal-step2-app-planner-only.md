# Spec 2026-12-14 stream-d: legacy removal step 2, app planner-only (free)

Chris approved removing the legacy Q&A path (2026-12-14). Plan on main:
docs/proposals/2026-12-14-legacy-removal-plan.md (read sections 1 app/public, 3, 6 and 7 in
full). This task is step 2 only.

Do (plan section 7, step 2, and section 6):
- app/main.py planner-only: the research planner is the only flow; drop the chat-profile
  selector (plan section 6 recommendation). Keep auth, the rate limit before handle_idea, startup
  checks, the planner chat wiring and everything the planner path uses.
- Delete app/render.py, tests/test_app_render.py, public/claims.js, public/guide.svg; edit
  custom.css and chainlit.md as the plan says.
- 1 to 2 routing tests: an incoming message reaches the planner handler; nothing in app/ imports
  mlsec_planner.agent.graph / agent.state / rag_trace / generation.answer (static check in a
  test).
- Core modules stay (stream-a deletes them in step 3).

Do not: touch src/ (stream-a is moving helpers in parallel), the 8 HELD security tests,
.chainlit/config.toml (orchestrator, step 4), pyproject, settings, prompts. Never read .env; do
not start the app against OpenRouter.
Acceptance: `uv run just test` green; report max 8 lines incl. test counts (deleted and added
named) and anything Chris must click through.
