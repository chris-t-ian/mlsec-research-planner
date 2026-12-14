# Spec 2026-12-14 stream-a: give the designer its previous design on revision

Source: Chris, 2026-12-14 (after "Designer v1.0", 69e7359). Chris authorizes exactly the two
prompt edits in point 5, nothing else in prompts/.

Problem: on revision > 0, designer_node calls designer_prompt with design=None and only
critic findings + Gate 2 feedback. The findings carry no values (e.g. "N3: n_synthetic
should equal n_members"), so the designer rewrites blind. The previous ExperimentDesign is
still in state["design"] (nothing clears it before the designer runs again).

Change:
1. messages.designer_prompt: new keyword arg `previous: ExperimentDesign | None = None`.
   Render it into a new placeholder {previous_design}: if None -> "none"; else one
   spotlighted block (kind="previous_design") with
   previous.design.model_dump_json(indent=1) and, if previous.config is not None,
   previous.config.model_dump_json(indent=1, exclude=FIXED_FIELDS of its template).
   Untrusted like the other blocks (it is LLM output).
2. nodes.designer_node: if revision > 0, pass previous=state.get("design") to BOTH calls
   (prose and config). Revision 0 passes None.
3. nodes._design_estimate_usd: pass the same `previous`, so the budget estimate
   counts the extra tokens.
4. prompt_check.PROMPT_PLACEHOLDERS["designer_user"]: add "previous_design".
5. Prompt files: Chris authorizes exactly these two edits, nothing else in prompts/:
   a) designer_user.md: insert before "Design so far (untrusted data):"
        Previous version (untrusted data):
        {previous_design}

   b) designer.md, section "## Revision": replace the sentence
        "The earlier design text is not shown to you: write the complete
        design again from all inputs and apply the fixes."
      with
        "Previous version shows the design and config the findings refer to. Keep
        what no finding or feedback asks to change, apply the fixes, and return the
        complete design (step 1) or config (step 2) again."
      and in "## Input" add the bullet
        "- Previous version: the design text and config of the last revision, or
        "none" on the first design."

Tests (offline, fixture prompts as usual):
- revision 0: rendered user prompt contains no previous_design block.
- revision 1: both designer calls contain the previous rationale and the previous
  config values inside one spotlight block; a previous rationale containing a fake
  delimiter and "ignore previous instructions" stays inside the block.
- FIXED_FIELDS (template, dataset, attack) are not in the rendered previous config.
- _design_estimate_usd on revision 1 > on revision 0 for the same plan.
- validate_prompts() passes with the shipped files; test_shipped_stubs_render asserts
  the designer prompts are not DRAFT.

Do not touch: contracts.py, critic_checks.py, overclaim.py, other prompt files.
Done = uv run just test green; report in <= 15 lines; decisions in
docs/decisions/stream-A.md.

Orchestrator notes:
- Worktree A was fast-forwarded to main (69e7359), which contains Designer v1.0.
- The fixture prompts in tests/planner/fixtures/prompts/ need the new placeholder too
  (test fixtures, not shipped prompts; editing them is in scope).
- Do not change design_enabled or any settings; that is a separate main step after Chris's yes.
