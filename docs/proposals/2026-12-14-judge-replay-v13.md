# Judge replay v1.3 (2026-12-14)

Config: judge.md v1.3 (judge_retry.md final, retry carries the rejected answer) x
google/gemini-3.5-flash-lite-20260721. Contexts: the Dec 11 set (7 dev-01, dev-03 and dev-04
v4-flash r1), --repeats 3, 27 calls. Stop reason: done. Full table:
docs/proposals/2026-12-14-judge-replay-v13-table.md.

Cost: measured $0.2610 (cap 0.35). Billed $0.2033 (usage 16.8780 -> 17.0812). Billed/measured
0.78 (Dec 11: 0.57).

## Against the acceptance criteria (autonomy section 4, P3)

| Criterion | Result | Pass |
| --- | --- | --- |
| dev-01 >= 70 % already_done (7 contexts x 3) | 11/21 = 52 % (repeat 1: 4/7, 2: 6/7, 3: 1/7) | no |
| dev-03 always partially_done | 3/3 | yes |
| dev-04 not worse | no_prior_work_found 3/3, "acceptable" per dev.yaml (Dec 11 n=1: partially_done) | yes by label; verdict changed |
| no surviving dimension conflict | 0/27 | yes |
| quote-failure rate not higher | 1 failed quote in 27 answers (dev-01 v4.1 r1, repeat 2: already_done with 0 verified quotes) | n/a (no Dec 11 baseline at n=3) |

Reference Dec 11 (n=1): v1.2 x 3.5-lite dev-01 4/7 (57 %). v1.3 is not better on dev-01 at n=3.

## Observations
- 9 of 10 dev-01 partially_done answers name `target` as the uncovered dimension (1 method_family).
  Same pattern as Dec 11 ("specific dataset/generator combination: TVAE on Adult"). Bake-off
  check of Dec 10: no retrieved passage of 2508.21146 mentions Adult in any run, so the judge
  context does not show that the target is covered. Part of the gap may be retrieval, not prompt.
- Variance per context is high (same context gives both verdicts across repeats).
- The replay does not record the judge's free text for the uncovered dimension (column
  "uncovered" is "(missing)" in every row). Plumbing fix needed before any further prompt
  iteration (free, stream-a).
- dev-03 retry rows: no conflict survived; retries used in 10/27 calls.
- One answer kept already_done with its only quote failed (no verified quote). Per the scoring
  rule (T4) this run does not count as a pass.
