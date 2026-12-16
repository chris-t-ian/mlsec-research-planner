# Freeze sheet, click-through checklist, eval plan (2026-12-16, orchestrator, for Chris)

State: main d6c2eb8. Model IDs, the freeze and test-set work are Chris-only; this file only
lists the current values and recommendations.

## 1. Freeze sheet (planned Dec 18, proposed today)

### Models (config/settings.yaml)
| Role | Current ID | Recommendation |
| --- | --- | --- |
| main (planner, workers, designer, writer) | deepseek/deepseek-v4-flash-20260423 | freeze |
| judge | google/gemini-3.5-flash-lite-20260721 | freeze (v1.3 replay with external abstract slots: dev-01 21/21) |
| critic | google/gemini-3.1-flash-lite-20260507 | freeze (O3 dev: recall 18/21, rubric 18/18) |
| eval_judge | openai/gpt-5.4-nano-20260317 | decide with section 3 (DeepEval grader). Nano was weakest on the O3 task (recall 14/21, rubric 11/14) |
| fallback | openai/gpt-oss-120b | blocked by the org guardrail (handoff section 3); unused because use_fallback_model false. Either leave as is and say so, or remove |
| retrieval_tuning | deepseek/deepseek-v4.1-flash-20260910 | legacy Q&A only, read by no planner code path: prune |

### Prompts (src/mlsec_planner/agent/planner/prompts/, freeze = these commits)
planner.md 4dc67d7 (Dec 15), planner_user.md 5c09fdb, planner_prior_work.md 5c09fdb,
worker.md 5c09fdb, worker_user.md 1603195, judge.md fd4c848 (v1.3), judge_retry.md fd4c848,
judge_user.md 1603195, designer.md 7f57a08, designer_user.md 7f57a08,
critic_overclaim.md f06040a (shipped, option A), critic_overclaim_user.md 2ecd6d2.
No file is still marked DRAFT.

### Tuning (config/settings.yaml planner:, config/strategies.yaml)
| Parameter | Value | Status | Recommendation |
| --- | --- | --- | --- |
| max_lit_rounds | 3 | Chris Dec 9 | freeze |
| saturation_min_new_papers | 3 | Chris Dec 9 | freeze: offline check (Dec 14) shows the rule never stopped a pivot early; a top-30 rule saves 2-8 rounds but loses 1-3 expected papers |
| worker_max_tool_calls | 6 | PLACEHOLDER | freeze at 6 (no evidence for a change) |
| judge_max_passages_per_paper | 3 | PLACEHOLDER | freeze at 3: dev-01 check showed 1..5 changes nothing |
| lit_top_k | 10 | PLACEHOLDER | freeze at 10: dev-01's gap is now covered by targeted search + external slots (dev eval verdict 13/15, citation 75 %); no paid repeats needed (T4) |
| judge_max_papers / ranking | 30 / score | Chris Dec 10 | freeze |
| external abstract slots K | 5 (code constant) | Chris Dec 15 (option A) | freeze |
| fetch_k / max_chunks_per_paper | 30 / 2 | strategies.yaml | freeze |
| run_budget_usd | 0.15 | Chris | freeze |
After your yes the orchestrator removes the three PLACEHOLDER comments on main (values unchanged).

## 2. Click-through checklist (Dec 17, live app, about $0.02 per run on your key)
Start: `uv run just app` (http://localhost:8000). Demo cases recorded: dev-01, dev-03.
- Gate 1: approve; refine with a new idea (input validation re-applied); stop; timeout message.
- Progress: worker steps per round, targeted search step, second judge pass head with N.
- Verdict: wording "already done" / "partially done" / "among N papers judged"; "(unverified)"
  flag when quotes fail; quotes are plain text, no clickable links.
- Gate 2 card: pipeline diagram (MIA), config table, C1 warning (no estimate, expected),
  T1 warning (not runnable, expected), O3 findings; actions approve / revise with feedback / stop.
- Writer report; run end message; budget exhausted message (set a tiny budget once).
- Reopened chat thread is read-only (confirm this is acceptable).
- Rejected input: an idea containing an injection-style instruction gets a friendly refusal.
- Demo badge and offline replay: after today's replay-key fix and re-record.
Suggested walkthrough cases: dev-01 (known answer, already done, design anyway -> Gate 2),
dev-03 (partially done, SAE, open part named), one Gate 1 correction (white-box MIA), one
rejected input. dev-04 as backup ("among N papers judged").

## 3. Evals: planned vs status
| # | Eval | Status | Cost |
| --- | --- | --- | --- |
| A | Novelty benchmark: 5 dev + ~15 test ideas; verdict vs label, expected paper retrieved / in context / cited, quote validity, design reached, cost; cluster bootstrap CIs (scripts/run_eval.py) | built, dev run done (verdict 86.7 %, citation 75 %); test set missing (Chris) | ~15 x 3 x $0.02 ≈ $0.90 billed; above the $0.50 day cap -> split over 2 days or a one-off go |
| B | Critic on planted errors: held-out O3 set (scripts/replay_critic_o3.py) | built, dev done; held-out not run (orchestrator never reads it) | ~$0.03 |
| C | DeepEval: faithfulness, contextual precision, G-Eval verdict rubric, tool correctness | not installed; needs dependency check (Intel wheel), OpenRouter model wrapper, telemetry opt-out, eval_judge | ~$0.10-0.30 depending on metrics |
| D | Ablations: agent vs pipeline, 1 vs 3 workers | dropped Dec 15 (future work) | - |
| E | Plots of A-C; Langfuse traces (observability, not an eval) | not built | free / free tier |

Recommendation (keep DeepEval, drop one): drop the **G-Eval verdict rubric** inside C.
- It duplicates A's verdict accuracy, which is scored deterministically against your labels.
- It is the only metric where the grader judges the judge. With it dropped, eval_judge only
  grades deepseek output (writer report, workers), so the stronger gemini-3.1-flash-lite (the
  critic) becomes a valid grader instead of nano.
- Keep faithfulness (writer report vs quoted passages: no deterministic equivalent), tool
  correctness (no LLM, shows function calling), contextual precision (RAG view of the judge
  context, labels from the benchmark).
- A and B stay: both are built and cheap, and the README already reports from them.
- README "LLM grading" limitation then needs one sentence changed (DeepEval faithfulness is
  LLM-graded, metrics on verdicts stay deterministic).
