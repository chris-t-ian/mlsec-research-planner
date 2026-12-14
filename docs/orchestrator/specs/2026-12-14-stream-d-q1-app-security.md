# Spec 2026-12-14 stream-d: Q1 security wiring, app part (free)

Chris approved Q1 (2026-12-14): input validation and output link/image filter on the planner
path; no canary. stream-a does the core part in parallel (core idea guard and filtering of core
outputs). Rate limiting already runs in app/main.py.

Do:
1. handle_idea: before run_planner, validate the idea with
   security.input_validation.validate_input (configured limits; the same settings the old Q&A
   path used). Invalid: one friendly message (reason reworded for an "idea"), no run. Valid: pass
   the normalized text on. When stream-a's prepare_idea lands, the orchestrator will ask you to
   switch to it; keep the call in one place.
2. Every place the app renders LLM-generated or retrieved text as markdown (Gate 1 plan view,
   Gate 2 card incl. design text, threats, critic findings, quotes, run-end report, progress
   steps' tool output) passes through security.output_filter.filter_markdown at the render
   boundary (defence in depth even if core filters too). List every render point in the decision
   log. Escaping that exists today stays.
3. Tests offline: invalid ideas never reach run_planner; an LLM field with an external image /
   non-allowlisted link / javascript: link renders with the removal marker at each render point;
   arXiv links survive.
Do not: src/, settings, prompts, the 8 HELD tests.
Acceptance: `uv run just test` green; report max 8 lines.
