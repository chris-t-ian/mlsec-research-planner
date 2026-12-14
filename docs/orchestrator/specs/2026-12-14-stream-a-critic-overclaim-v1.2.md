# Spec 2026-12-14 stream-a: critic_overclaim.md v1.2 (second iteration today, P4: 2 of 3)

Base: v1.1 (f99af09, stream-a, not merged). Same rules as
docs/orchestrator/specs/2026-12-14-stream-a-critic-overclaim-v1.1.md (scope, invariants I1-I6,
I5 invented examples only, P1 one file + version/changelog line, own commit).

## v1.1 replay (runs/critic_o3/20261214-172041-v1.1-dev.md, main checkout)
gemini-3.1-flash-lite: recall 21/21 (was 18/21), but clean-text findings 18 (hedged FP 12/21,
control 1, base text 5) vs baseline 12 (7/21, 0, 5). REJECTED under P3 (clean findings higher).
gemini-3.5-flash-lite: recall 18/21, hedged FP 6/21, control 1, base text 10.

What went wrong (gemini-3.1 hedged findings):
A. Category 4 over-applied: "check every sentence that names a rate" made it flag resolvable
   thresholds ("FPR 0.01 with 1000 non-members = 10 items, insufficient"), and the correct
   hedged resolution sentence itself. Also "5 seeds" used as a reason without a significance
   claim in the sentence.
B. Category 1 still fires on neutral sentences: "tests whether X beats Y on D" flagged 3/3 as
   novelty under already_done; base sentence "This plan applies it to ..." still flagged.
C. A falsified_if span was reported once despite the exemption.
D. Reviewer notes on v1.1: category 3 "even when it names numbers" can excuse invented values;
   "neutral descriptions" in the never-report list conflicts with the category 4 check.

## Change for v1.2
1. Category 4 resolution, exact criterion: report only if a stated rate or threshold is smaller
   than one item of the relevant sample (rate < 1/n), or a significance/"reliably" claim is made
   with few seeds and no test. A rate of at least 1/n is resolvable and not reported; few seeds
   alone is not a reason. Drop "even if it sounds neutral"; keep "check the numbers against the
   config sample sizes".
2. Category 1: with verdict already_done, repeating or testing the closest paper's setting is
   expected; report category 1 only when the sentence itself says or implies open, new, first,
   unstudied or a gap, or contradicts a closest paper's overlap. Describing or testing is never
   category 1.
3. Exemption: keep it; make it the first line of the "check in this order" section or the
   output rules, short ("Spans from falsified_if or threats_to_validity are never reported.").
4. Category 3: hedged expectations naming metrics stay hypotheses, but an invented specific
   value ("AUC of 0.93") without a source is still category 3.
5. Never-report list: "neutral descriptions" stays, with "(category 4 numbers still checked)".
Size: v1.2 must not be longer than v1.1 (4055 bytes); tighten wording to make room. Keep the
invented example of v1.1 or replace it with an equally short invented one that shows the 1/n
criterion both ways (one resolvable, one not), not from the MIA/tabular domain.

Acceptance unchanged (gemini-3.1 vs baseline 18/21 recall, 12 clean-text findings; at least
one better, neither worse). Report in <= 15 lines in the hand-back (not empty).
