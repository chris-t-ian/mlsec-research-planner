# Spec 2026-12-10 stream-a: A2.4 critic (deterministic checks + real critic node)

Worktree: /Users/chris/Desktop/Weiterbildung/mlsec-planner-A, branch stream-a, at main d7650cf.
Source of truth: docs/critic-checks.md v1.0 (Chris). Implement its rows exactly; do not add,
drop or re-grade rows. Every finding: check = the row's CheckName (O1/O2 use OVERCLAIMING with
origin="deterministic"), severity/target/ref as in the table, message names the row id
(e.g. "B1: ..."), friendly, no submitted free text beyond the offending field name/value
needed to fix it, <= 800 chars.

## Goal
1. agent/planner/critic_checks.py: implement Q1-Q3, B1-B3, S1, N1-N5, C1-C3, T1-T2, O1-O2.
   - Thresholds as named module constants with the row id in a comment
     (e.g. `RECOMMENDED_SEEDS = 5  # S1, docs/critic-checks.md`), no settings keys (Chris put
     none in settings.yaml; do not touch it).
   - Q1 uses QUOTE_MATCHER only.
   - Prose-only design (config None): config rows skip; T2 fires.
   - C2 limit: cpu_hours_limit_local from the coefficients the designer used
     (DesignerDeps.estimate_coefficients); no estimate -> C1 only.
     The unused `budget_usd_remaining` parameter may be dropped (agent/ code, not contracts).
   - N5: d_sae table in code with exactly one entry, gpt2-small-res-jb -> 24576 (from the table;
     invent no other values). Unknown release: interim = warning "N5: d_sae unknown for
     <release>, feature ids not checked" (pending Chris, see open question); keep it one line to change.
   - O1: case-insensitive phrase match on "novel", "first to", "never been" in the design's
     rationale / expected_outcome fields (name the exact ExperimentDesign fields in the D-number).
     Word-boundary match ("novelty" must not fire "novel"? -> decide, test, log in D-number).
   - O2: "tpr_at_fpr_0" in expected_outcome or falsified_if.
2. Real critic node replacing critic_interim_node (D32): runs all deterministic checks, stores
   CriticReport(revision=state revisions, findings). Wire after_critic: needs_redesign and
   revisions_left > 0 -> designer, and the critic node increments `revisions` in that case
   (otherwise the loop is unbounded; test that it terminates at MAX_REVISIONS). Otherwise Gate 2.
   Critic findings reach the designer prompt only inside spotlight blocks (already D31).
   Delete the stand-in; CRITIC_IMPLEMENTED -> True; replace the "critic not implemented" warning
   with "overclaiming LLM check not implemented" (O3 pending), same places (Gate 2 payload,
   ResearchReport.warnings), behind its own flag.
3. No LLM call in the critic (O3 is out of scope; no prompt file, no stub).

## Acceptance
- Per-row unit tests: fires / does not fire at the boundary (e.g. 4 vs 5 seeds, 999 vs 1000).
- Graph tests (SQLite checkpointer, strict msgpack): design blocker -> designer -> revised ->
  Gate 2; repeated blockers stop at MAX_REVISIONS and go to Gate 2 with the blockers shown;
  assessment blocker (Q2) never routes; flag off graph unchanged.
- `uv run just test` green, offline, no test weakened; removed xfails listed.

## Do not touch
contracts.py, prompts/, config/settings.yaml, config.py, tools/sources/, experiments/,
docs/critic-checks.md. No paid calls.
If a row cannot be implemented as written against the contracts: STOP and report (no workaround).

## Planned stop
One or two commits, D-number(s) in docs/decisions/stream-A.md, report <= 15 lines.
