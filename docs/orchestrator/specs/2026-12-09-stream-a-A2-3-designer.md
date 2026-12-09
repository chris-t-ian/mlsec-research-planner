# Spec 2026-12-09 stream-a: A2.3 Experiment designer node (DRAFT prompt stubs)

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-A, branch stream-a, at main 63551f2.
Chris decision (2026-12-09): stream-a creates the designer prompt files as DRAFT stubs (first
line exactly "DRAFT: Chris replaces this", the existing stub convention); tests use fixture
prompts. Critic (A2.4) and Gate 2 (A2.1 Part 1) stay parked (Chris inputs pending).

## Behaviour
- `designer_node` (nodes.py:614) as documented in contracts/deps:
  1. template = `template_for(plan.topic)` in code (the LLM never picks it).
  2. First structured output: `DesignOut` (prose). Input: the idea, the final plan, the
     assessment (verdict label, gaps, closest work with overlap/difference). Quotes and any
     retrieved text go only inside spotlight delimiters (existing spotlight.py), never as
     instructions. On a revision (state `revisions` > 0), include the critic findings and/or
     Gate 2 feedback as data.
  3. If a template exists: second structured output with
     `TEMPLATES[template].llm_json_schema()` (strict; OpenRouter `provider.require_parameters:
     true` as for other structured calls); FIXED_FIELDS set by code; validate with the Pydantic
     config class. A validation failure goes through the existing parse-retry policy (one retry
     with feedback, then FAILED). No template -> prose-only design, config None.
  4. Estimate: `DesignerDeps` gets an optional `estimate_coefficients` (None by default, since
     Chris has not measured them). None -> `estimate=None`; given -> call
     `experiments.estimate.compute_estimate(config, coeffs)`.
  5. Return `ExperimentDesign(revision=..., topic, template, design, config, estimate)`.
- Budget: a `budget_guard` phase before the designer (same pattern as literature/judge);
  each LLM call guarded.
- Model: use the configured role for the designer if one exists in settings; if no designer
  model role exists, STOP and report (model IDs are Chris's).
- Prompt files: `agent/planner/prompts/designer.md` and `designer_user.md` as DRAFT stubs with
  the placeholders the node fills; `render_prompt` must accept them. Do not write real prompt
  content beyond a minimal neutral stub.
- Graph: add the designer behind a new flag `planner.design_enabled` (default false, add to the
  planner settings model and settings.yaml under `planner:` with a comment "Chris enables after
  writing the designer prompts"). With the flag on: after_judge (not already_done) -> designer
  -> writer for now (critic and Gate 2 are wired later). With the flag off: graph unchanged.
  If adding the key needs a config.py change outside the planner model, stop and report.
- Writer/Markdown: design section already exists; check it renders the new design.

## Acceptance
- Tests with fake LLMs and fixture prompts: MIA topic -> config validates and FIXED_FIELDS set
  by code even if the fake LLM tries to set them; topic without template -> prose-only;
  invalid config -> one retry with feedback then FAILED; spotlighting of quotes in the user
  message; budget refusal before the designer; estimate None without coefficients and filled
  with fake coefficients; flag off -> graph identical to before (existing graph tests pass).
- Remove designer xfails only for implemented behaviour. `uv run just test` green; no test
  weakened; offline. Decision logged (D-number).

## Do not touch
contracts.py, existing prompt files, tools/sources/, experiments/ (import only), retrieval/,
benchmarks/, CLAUDE.md, docs/handoff.md, model IDs/prices, pyproject.toml/uv.lock. No paid calls.

## Planned stop
One or two commits, green: report (max 15 lines).
