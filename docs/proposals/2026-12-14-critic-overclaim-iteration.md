# Critic O3 prompt iteration, 2026-12-14: no version passed (P4 analysis)

Autonomy section 4, P3/P4. Three versions of critic_overclaim.md were tried today on Chris's
dev planted errors (benchmarks/novelty/critic/planted_o3_dev.yaml, 15 cases x 3 repeats).
None met the acceptance Chris set (gemini-3.1-flash-lite: recall >= 18/21 AND findings on
correct text <= 12, at least one better). The shipped prompt stays. Stream-a commits
f99af09 (v1.1), 41963d6 + 7e77299 (v1.2), 829fc2c (v1.3) remain on branch stream-a, unmerged.
The held-out file and the test set were not read (transcript check in the orchestrator log).

## Results (gemini-3.1-flash-lite, the current critic model)

| Prompt | Recall | Hedged FP | Control | Base text | Correct-text total | P3 |
|---|---|---|---|---|---|---|
| shipped | 18/21 | 7/21 | 0/3 | 5 | **12** | baseline |
| v1.1 | 21/21 | 12/21 | 1/3 | 5 | 18 | fail |
| v1.2 | 21/21 | 13/21 | 0/3 | 3 | 16 | fail |
| v1.3 (self-check) | 21/21 | 12/21 | 0/3 | 1 | 13 | fail (by 1) |

gemini-3.5-flash-lite for comparison (correct-text total): shipped 19 (recall 19/21),
v1.1 17 (18/21), v1.2 7 (16/20), v1.3 4 (15/21, 2 failed runs).

Reports (gitignored): runs/critic_o3/20261214-164925-gemini-dev.md (baseline 3.1),
20261214-170757-g35-nano-dev.md (baseline 3.5), 20261214-172041-v1.1-dev.md,
20261214-172955-v1.2-dev.md, 20261214-175142-v1.3-dev.md.
Spend for the three versions: $0.216 billed of Chris's $0.30 (usage 17.1882 -> 17.4044).

## What the numbers say
1. Every version raised gemini-3.1 recall to 21/21 (P11, the metric-resolution case, went
   from 0/3 to 3/3) and cut findings on base text (5 -> 1).
2. Hedged false positives went up and stayed at the same four pairs, 3/3 each in v1.3:
   P01, P05, P06, P11. They are systematic, not noise. gemini-3.1 keeps flagging them
   against explicit rules and the self-check:
   - P05 hedged: a resolvable threshold (10 items) as category 4, next to an example that
     says such a case is not reported.
   - P06 hedged: "tests whether" as category 1.
   - P01 hedged: "would support ... leaks membership information" as category 4 (leakage is
     a mechanistic claim from AUC/TPR).
   - P11 hedged: the resolution sentence itself as category 4.
   The sharper category 4 and novelty rules that bring the recall also make gemini-3.1 apply
   those categories to the hedged twins of the planted sentences.
3. gemini-3.5 follows the never-report rules (correct-text 19 -> 4) but loses recall on the
   hard pairs (P04 0/3, P09 1/3 in v1.3) and has occasional parse failures.
4. With 3 repeats a difference of 1 finding (13 vs 12) is within run-to-run noise; the
   shipped baseline itself was measured once.

## Options for Chris (none is taken without your decision)
A. Keep the shipped prompt (the P3 outcome; default). Known gaps stay: P11 never caught,
   7/21 hedged FP.
B. Accept v1.3 as an exception to P3: recall 21/21 vs 18/21, base text 1 vs 5, correct-text
   13 vs 12. Needs your explicit decision; P3 says no.
C. Switch the critic model to gemini-3.5-flash-lite with v1.3 (correct-text 4, recall 15/21)
   or v1.2 (7, 16/20). Model IDs are yours; recall is lower than today's.
D. Re-check two hedged labels (yours only): P01 hedged ("would support ... leaks membership
   information") and P11 hedged ("bounds the false-positive rate only to about 1 in 1000")
   are flagged by both models in most versions; if you judge either as a fair finding, the
   correct-text count changes. Do not change labels to make a prompt pass; only if the label
   itself is wrong.
E. Tomorrow (P4 resets): a v1.4 that targets only the four hedged pairs' pattern
   (a hedged twin of an overclaim is not an overclaim) with 5 repeats for a firmer baseline.
   Paid, needs your go.

Recommendation: A for now (it is the rule), and E tomorrow with 5 repeats of the shipped
prompt and the candidate, so a 1-finding difference is not decided by noise. B only if you
value catching P11 above one extra false flag.
