# Eval summary

## Overall (95 % cluster bootstrap CI)

| metric | value [95 % CI] (n items, n runs) |
|---|---|
| verdict accuracy | 73.6% [55.8%, 90.6%] (18 items, 53 runs) |
| expected-paper retrieval (merged literature) | 97.6% [90.5%, 100.0%] (14 items, 42 runs) |
| expected-paper citation (verified quote) | 61.0% [38.1%, 82.9%] (14 items, 41 runs) |
| design reached | 96.3% [88.9%, 100.0%] (18 items, 54 runs) |
| mean cost per run (USD) | 0.018 [0.016, 0.020] (18 items, 54 runs) |

## Per item

| item | runs (failed) | judge failures | verdict accuracy | expected-paper retrieval (merged literature) | expected-paper citation (verified quote) | design reached | mean cost per run (USD) |
|---|---|---|---|---|---|---|---|
| test-01 | 3 (0) | 0 | 67% (n=3) | 100% (n=3) | 100% (n=3) | 100% (n=3) | 0.0218 (n=3) |
| test-02 | 3 (0) | 1 | 50% (n=2) | 100% (n=3) | 100% (n=2) | 67% (n=3) | 0.0213 (n=3) |
| test-03 | 3 (0) | 0 | 0% (n=3) | 67% (n=3) | 0% (n=3) | 100% (n=3) | 0.0163 (n=3) |
| test-04 | 3 (0) | 0 | 100% (n=3) | 100% (n=3) | 100% (n=3) | 100% (n=3) | 0.0155 (n=3) |
| test-05 | 3 (0) | 0 | 33% (n=3) | 100% (n=3) | 67% (n=3) | 100% (n=3) | 0.0139 (n=3) |
| test-06 | 3 (0) | 0 | 33% (n=3) | 100% (n=3) | 100% (n=3) | 100% (n=3) | 0.0160 (n=3) |
| test-07 | 3 (0) | 0 | 100% (n=3) | 100% (n=3) | 100% (n=3) | 100% (n=3) | 0.0179 (n=3) |
| test-08 | 3 (0) | 0 | 67% (n=3) | 100% (n=3) | 67% (n=3) | 100% (n=3) | 0.0180 (n=3) |
| test-09 | 3 (0) | 0 | 100% (n=3) | 100% (n=3) | 0% (n=3) | 100% (n=3) | 0.0152 (n=3) |
| test-10 | 3 (0) | 0 | 100% (n=3) | 100% (n=3) | 67% (n=3) | 67% (n=3) | 0.0164 (n=3) |
| test-11 | 3 (0) | 0 | 100% (n=3) | 100% (n=3) | 33% (n=3) | 100% (n=3) | 0.0211 (n=3) |
| test-12 | 3 (0) | 0 | 100% (n=3) | 100% (n=3) | 33% (n=3) | 100% (n=3) | 0.0229 (n=3) |
| test-13 | 3 (0) | 0 | 100% (n=3) | - | - | 100% (n=3) | 0.0154 (n=3) |
| test-14 | 3 (0) | 0 | 100% (n=3) | - | - | 100% (n=3) | 0.0178 (n=3) |
| test-15 | 3 (0) | 0 | 100% (n=3) | - | - | 100% (n=3) | 0.0141 (n=3) |
| test-16 | 3 (0) | 0 | 0% (n=3) | 100% (n=3) | 0% (n=3) | 100% (n=3) | 0.0160 (n=3) |
| test-17 | 3 (0) | 0 | 67% (n=3) | 100% (n=3) | 100% (n=3) | 100% (n=3) | 0.0187 (n=3) |
| test-18 | 3 (0) | 0 | 100% (n=3) | - | - | 100% (n=3) | 0.0285 (n=3) |

Judge failures (not in the accuracy and citation denominators): test-02 r2.
Bootstrap: items resampled with replacement, then runs within each chosen item; 2000 resamples, seed 0, percentile interval. With fewer than 2 items: no CI.
Measured total cost: $0.9801 of --max-total $1.50.
Stop reason: done.
