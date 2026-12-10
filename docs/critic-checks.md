Routing per contract: blocker + target design -> back to designer (max 2 revisions);
blocker + target assessment -> never routes, shown as blocker at Gate 2. Warnings only shown.

| # | check | fires when | severity | target | ref | source of the rule |
|---|---|---|---|---|---|---|
| Q1 | quote_match | a cited quote fails `quote_matches` against its passage in JudgeContext (re-check, decision 3) | blocker | assessment | passage_id | decision 3 |
| Q2 | quote_match | verdict is UNVERIFIED (no valid quote left) | blocker | assessment | - | decision 3 |
| Q3 | quote_match | a closest_work entry has no verified quote left after dropping failed quotes | warning | assessment | paper_id | proposal |
| B1 | baseline | MIA: `baselines` contains neither `dcr` nor `domias` (only `dcr_diff`) | blocker | design | config.baselines | proposal: Ward et al. compare against DCR family + DOMIAS |
| B2 | baseline | MIA: fewer than 2 baselines | warning | design | config.baselines | proposal |
| B3 | baseline | SAE: `random_suffix` missing (`no_suffix` alone does not control for optimisation) | blocker | design | config.baselines | proposal |
| S1 | seeds | len(seeds) < 5 (schema already enforces >= 3) | warning | design | config.seeds | Ward et al. use 5 |
| N1 | sample_size | MIA: `tpr_at_fpr_1e-2` in metrics and n_target_nonmembers < 1000 (schema allows 1000; 10 events -> very wide CI) | warning | design | config | proposal; schema rule is >= 10 events |
| N2 | sample_size | MIA: n_target_members != n_target_nonmembers | warning | design | config | paper: balanced |
| N3 | sample_size | MIA: n_synthetic != n_members | warning | design | config | paper: abs(S) = abs(T) |
| N4 | sample_size | SAE: n_prompts < 100 | warning | design | config.n_prompts | proposal |
| N5 | sample_size | SAE: any feature_id >= d_sae of the release (24,576 for gpt2-small-res-jb) | blocker | design | config.feature_ids | schema has no upper bound; needs a release -> d_sae table in code |
| C1 | budget | estimate missing (coefficients not set / not estimated) | warning | design | - | C1 in stream-C |
| C2 | budget | not needs_gpu and cpu_hours > cpu_hours_limit_local | blocker | design | estimate | proposal: designer must shrink n_members / epochs |
| C3 | budget | needs_gpu | warning | design | estimate | GPU renting possible, not a blocker |
| T1 | template_runnable | template is a stub (RUNNABLE False) | warning | design | template | stubs are by design |
| T2 | template_runnable | prose-only design (no template for topic) | warning | design | topic | decision 2 |
| O1 | overclaiming | deterministic: "novel", "first to", "never been" in rationale / expected_outcome | blocker | design | field | handoff verdict wording rule |
| O2 | overclaiming | deterministic: `tpr_at_fpr_0` named in expected_outcome or falsified_if | blocker | design | field | contracts comment: TPR@FPR=0 never carries a claim |
| O3 | overclaiming | LLM item (OverclaimOut) | warning | design | claim | only LLM check; blocker would let a noisy model loop the designer |