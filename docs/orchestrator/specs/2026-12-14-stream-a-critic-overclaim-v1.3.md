# Spec 2026-12-14 stream-a: critic_overclaim.md v1.3 (third and last iteration today, P4: 3 of 3)

Base: v1.2 (7e77299, stream-a, not merged). Same rules as the v1.1 spec (scope one file,
I1-I6, I5 invented examples only, no dev/test/held-out content, P1 version + changelog line,
own commit). Do not read benchmarks/novelty/critic/planted_o3_heldout.yaml or
benchmarks/novelty/test*.yaml.

Chris decided: acceptance counts ALL correct text: for gemini-3.1-flash-lite, recall not lower
than 18/21 AND findings on correct text (hedged FP + control + base-text findings) not higher
than 12 (baseline), at least one better.

## v1.2 replay (runs/critic_o3/20261214-172955-v1.2-dev.md, main checkout)
gemini-3.1: recall 21/21, correct-text findings 16 (hedged 13, control 0, base 3): rejected.
gemini-3.1 ignores the never-report rules: it flags "FPR 0.01 with 1000 non-members = 10 items"
next to an example saying such a case is not reported, and flags "tests whether" as novelty.
gemini-3.5: recall 16/20, correct-text findings 7.

## Change for v1.3: one structural change, nothing else
Add a final self-check step the model performs before returning (in the output rules):
for each candidate item, check it against the never-report list and the category definitions,
and drop it if (a) the span is from falsified_if or threats_to_validity, (b) it is a hedged
hypothesis without an invented specific value, (c) it only describes or tests what the plan
does and the problem is category 1, (d) a category 4 rate is at least one item of the sample
(rate >= 1/n). Keep the list short and phrased as yes/no checks. Returning an empty list after
the check is correct.
Size: at most 4300 bytes; tighten other wording if needed. No new examples. The output schema
does not change (no new field for the check: the model does it silently).

Report in <= 12 lines in the hand-back (not empty): commit, bytes, the added text verbatim,
test summary.
