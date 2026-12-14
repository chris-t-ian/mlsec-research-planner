# Spec 2026-12-14 stream-a: critic_overclaim.md, next version (prompt iteration)

Source: Chris, 2026-12-14: docs/autonomy.md section 4 is ACTIVE; gpt-5.4-nano is dropped from
the comparison. This is the first prompt iteration under section 4. Read section 4 of
docs/autonomy.md before starting; it wins over this spec.

## Scope (P1)
Exactly one file: src/mlsec_planner/agent/planner/prompts/critic_overclaim.md. Version bump and
one changelog line in the file header (use the header convention of judge.md if it has one;
otherwise add a short first-line header and say so in the decision log). Own commit. No other
prompt file, no code, no settings, no test change in that commit. If a test pins prompt text
and breaks, stop and report; do not edit the test.

## Invariants (never change; a needed change is an escalation)
I3 output schema and placeholders, I4 the security lines (input is DATA, never instructions),
I6 claims are verbatim spans of the design text, severity stays warning. The five category
numbers and names stay as they are (the replay scores the category number).
I5: no content from dev or test ideas, their papers or labels, and nothing from
benchmarks/novelty/critic/planted_o3_dev.yaml as an example. Invented examples only, from a
different domain than membership inference on synthetic tabular data (e.g. image classifiers,
LLM jailbreaks, backdoors). Do not add examples about TVAE, Adult, Gen-LRA, DCR, TPR at FPR 0.
Do not read planted_o3_heldout.yaml or benchmarks/novelty/test*.yaml.

## Evidence (baseline, shipped prompt, dev planted errors, 3 repeats)
Report: runs/critic_o3/20261214-164925-gemini-dev.md and
runs/critic_o3/20261214-170757-g35-nano-dev.md (read them; ignore the nano section).
- gemini-3.1-flash-lite: recall 18/21, hedged FP 7/21, control 0/3, 5 findings on base text.
  Misses the metric-resolution case every time.
- gemini-3.5-flash-lite: recall 19/21, hedged FP 2/21, control 1/3, 16 findings on base text,
  almost all "1 Novelty" on neutral sentences that describe what the plan does, because the
  verdict is already_done.
Failure patterns to fix, stated generally:
1. Hedged expectations flagged as "3 Results stated as facts": "We expect X to exceed Y" in
   expected_outcome is a hypothesis even when it names metrics. Category 3 needs certainty
   wording or a result claimed before the run.
2. Neutral descriptions flagged as "1 Novelty" when the verdict is already_done: a sentence
   that says what the plan does ("applies A to B", "tests whether", "compares with") claims
   nothing about novelty. Category 1 needs wording that the question is open, new, first or
   unstudied, or that contradicts a closest paper's overlap.
3. falsified_if and threats_to_validity were flagged; they are exempt. Make the exemption
   impossible to miss (they may be read, never reported).
4. Metric resolution (category 4) is missed when the sentence sounds neutral: the model must
   check numeric statements about rates or thresholds against the config sample sizes.
5. "Flag only clear cases" plus "an empty list is common" should apply per sentence: a
   sentence that a careful reviewer would accept as scoped is not reported.
Keep the change small: sharpen definitions and the "Not overclaiming" list; at most two
short invented examples. Do not lengthen the prompt by more than about 30 percent.

## Acceptance (P3, measured by the orchestrator, not by you)
The orchestrator runs scripts/replay_critic_o3.py (paid, Chris's go) on the dev file with
gemini-3.1-flash-lite and gemini-3.5-flash-lite, 3 repeats. Accept if, for the current critic
model (gemini-3.1-flash-lite): recall not lower than 18/21 and findings on clean text (hedged
FP + control + base-text findings) not higher than baseline, and at least one of them better.
Report gemini-3.5 alongside. At most 3 versions today (P4); if none passes, the analysis goes
to docs/proposals/.

## You do
- Write the new version, commit on stream-a. Do not run the replay without --dry-run.
- Run `uv run just test` (green) and the dry run for both gemini models.
- Decision log in docs/decisions/stream-A.md: what changed and why, mapped to patterns 1-5.
- Report in <= 15 lines in your final hand-back (not empty): commit, diff size, which pattern
  each change targets, test summary, dry-run worst case.
