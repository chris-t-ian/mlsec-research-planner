# Spec 2026-12-14 stream-a: Q1 security wiring, core part (free)

Chris approved Q1 (2026-12-14): wire input validation and the output link/image filter into the
planner path and add a poisoned-chunk spotlight test; skip the canary (planner prompts hold no
secret). Rate limiting already runs in app/main.py. Injection detection on the user's idea is NOT
part of this approval (it would also flag ideas about prompt injection); do not add it.
Background: docs/proposals/2026-12-14-legacy-removal-plan.md (gap table, 8 HELD tests).

Do:
1. Core idea guard: a function in src/mlsec_planner/agent/planner/ (e.g. prepare_idea) that runs
   security.input_validation.validate_input with the configured limits and returns the
   normalized idea or raises a typed error with the friendly reason (wording about an "idea", not
   a "question"). The planner node (graph entry) applies the same normalization as defence in
   depth, so a caller that skips prepare_idea still never sends unnormalized or over-long text
   to the LLM (decide how the node handles an invalid idea without a contracts change: e.g. the
   node returns FAILED; log it).
2. Output filter in core: the writer's report markdown and every LLM-generated text field that
   the app renders (plan text, verdict text / uncovered free text, design text, critic findings
   from O3) pass through security.output_filter.filter_markdown before they leave core, or core
   exposes one function the app must call; choose the smaller, safer option, list every field,
   and log the choice. Quotes are verbatim source text: decide whether links inside quotes are
   filtered too (recommend: yes, display only; quote verification runs before filtering).
   ALLOWED_DOMAINS is arxiv.org, semanticscholar.org, doi.org: check whether the planner shows
   OpenAlex links (openalex.org) and report; do not change the allowlist without saying so.
3. Poisoned-chunk tests (replace the guarantee of HELD
   test_visible_injections_are_flagged_but_only_passed_as_spotlighted_data): feed a worker and
   the judge a retrieved chunk containing an injection phrase (and a fake <<END-...>> delimiter);
   assert the phrase never appears in any system message, appears only inside a <<SRC-...>>
   block in user/tool messages, and the fake delimiter is neutralised.
4. Tests for 1 and 2 (offline): over-long, empty, invisible-char ideas; markdown image to a
   non-allowlisted host and a javascript: link in an LLM field are removed; arXiv links kept.
5. In docs/decisions/stream-A.md map each of the 8 HELD tests to its planner-path replacement
   (or "not replaced: <guarantee>, reason") so step 3 can delete them.
Do not: contracts.py, prompts, settings, app/ (stream-d wires the app side in parallel), the
HELD tests themselves (step 3 deletes them).
Acceptance: `uv run just test` green; report max 10 lines incl. the function names stream-d must
call and the HELD-test mapping summary.
