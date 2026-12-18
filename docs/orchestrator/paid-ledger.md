# Paid-run ledger (docs/autonomy.md section 5, B4)

Caps (B2): per run $0.15, per day (Europe/Berlin) $0.50, total until submission $3.00 (number to
confirm), reserve: no run starts if limit_remaining minus the run's worst case is below $2.50.
Billed = difference of `scripts/openrouter_usage.py` before and after (B3).
An entry is written before the run starts and completed after.

| date | command | question | stop criterion | usage before | usage after | billed | day sum | total |
|---|---|---|---|---|---|---|---|---|
| 2026-12-15 | backfill: all paid runs on Dec 15 before this ledger existed, each on Chris's explicit go (judge replay --add-passages, demo record x3 attempts, dev eval x2); details in log.md | see log.md | per-run caps | 17.4232 | 18.2829 | 0.8597 | 0.8597 | 0.8597 |
| 2026-12-16 | scripts/run_planner_e2e.py --idea-id dev-01 --budget 0.15 --auto-gate1 approve --auto-gate2 approve | Re-record demo dev-01 with per-run occurrence keys | one run, cap 0.15 | 18.2891 | 18.3016 | 0.0125 | 0.0125 | 0.8722 |
| 2026-12-16 | scripts/run_planner_e2e.py --idea-id dev-03 --budget 0.15 --auto-gate1 approve --auto-gate2 approve | Re-record demo dev-03 with per-run occurrence keys | one run, cap 0.15 | 18.3016 | 18.3156 | 0.0140 | 0.0265 | 0.8862 |
| 2026-12-17 | backfill: Chris's live app click-through runs (confirmed by Chris 2026-12-18 after the B6 refusal) | live check of the app | Chris | 18.3156 | 18.3799 | 0.0643 | 0.0643 | 0.9505 |
| 2026-12-18 | scripts/run_deepeval.py --run-dir runs/eval/20261215-175631 --max-total 0.40 | DeepEval faithfulness and contextual precision of the Dec 15 dev eval (eval C) | one command, --max-total 0.40 hard stop | 18.3799 | 18.3799 | 0.0000 | 0.0000 | 0.9505 |
| 2026-12-18 | scripts/run_deepeval.py --run-dir runs/eval/20261215-175631 --ideas dev-01 --max-total 0.05 --out runs/eval/20261215-175631/probe | Why does the gpt-5.4-nano grader fail? DeepEval probe on dev-01 | one command, --max-total 0.05 hard stop | 18.3799 | 18.3799 | 0.0000 | 0.0000 | 0.9505 |
| 2026-12-18 | scripts/run_deepeval.py --run-dir runs/eval/20261215-175631 --ideas dev-01 --max-total 0.15 --out runs/eval/20261215-175631/probe | Why does the gpt-5.4-nano grader fail? DeepEval probe on dev-01 | one command, --max-total 0.15 hard stop | 18.3799 | 18.3799 | 0.0000 | 0.0000 | 0.9505 |
| 2026-12-18 | scripts/run_deepeval.py --run-dir runs/eval/20261215-175631 --ideas dev-01 --max-total 0.15 --out runs/eval/20261215-175631/probe2 | Why does the gpt-5.4-nano grader fail? DeepEval probe on dev-01 | one command, --max-total 0.15 hard stop | 18.3799 | 18.3799 | 0.0000 | 0.0000 | 0.9505 |
| 2026-12-18 | scripts/run_deepeval.py --run-dir runs/eval/20261215-175631 --ideas dev-01 --max-total 0.15 --out runs/eval/20261215-175631/probe-haiku | Does the haiku-5.5 grader work? DeepEval probe on dev-01 | one command, --max-total 0.15 hard stop | 18.3799 | 18.4127 | 0.0329 | 0.0329 | 0.9834 |
| 2026-12-18 | scripts/run_deepeval.py --run-dir runs/eval/20261215-175631 --max-total 0.40 --out runs/eval/20261215-175631/deepeval-haiku | DeepEval faithfulness and contextual precision of the Dec 15 dev eval (eval C), grader haiku-5.5 | one command, --max-total 0.40 hard stop | 18.4127 | 18.5485 | 0.1357 | 0.1686 | 1.1191 |
| 2026-12-18 | scripts/run_deepeval.py --run-dir runs/eval/20261215-175631 --metrics faithfulness --strict-faithfulness --max-total 0.15 --out runs/eval/20261215-175631/deepeval-haiku-strict | Strict DeepEval faithfulness (ambiguous claims fail) on the Dec 15 dev eval, grader haiku-5.5 | one command, --max-total 0.15 hard stop | 18.5567 | 18.6352 | 0.0785 | 0.2471 | 1.1976 |
| 2026-12-18 | scripts/replay_critic_o3.py --cases benchmarks/novelty/critics/planted_o3_heldout.yaml --config <shipped critic_overclaim.md>:google/gemini-3.1-flash-lite-20260507 --repeats 3 --max-total 0.15 (direct, not via paid_run: held-out set refused by B7; Chris's go 2026-12-18, above day cap allowed) | Eval B: shipped critic on held-out planted errors | --max-total 0.15 hard stop | 18.6398 | 18.6595 | 0.0197 | 0.2668 | 1.2173 |
| 2026-12-18 | scripts/run_deepeval.py --run-dir runs/eval/20261215-175631 --metrics faithfulness --faithfulness-case core --strict-faithfulness --max-total 0.10 --out runs/eval/20261215-175631/deepeval-core-strict | DeepEval faithfulness, case core, strict, Dec 15 dev eval, grader haiku-5.5 | one command, --max-total 0.10 hard stop | 18.6661 | 18.6884 | 0.0223 | 0.2891 | 1.2396 |
| 2026-12-18 | scripts/run_deepeval.py --run-dir runs/eval/20261215-175631 --metrics faithfulness --faithfulness-case core --max-total 0.10 --out runs/eval/20261215-175631/deepeval-core-default | DeepEval faithfulness, case core, default, Dec 15 dev eval, grader haiku-5.5 | one command, --max-total 0.10 hard stop | 18.6922 | 18.7126 | 0.0204 | 0.3095 | 1.2600 |
| 2026-12-18 | scripts/run_eval.py --benchmark benchmarks/novelty/test.yaml --repeats 3 --budget-per-run 0.15 --max-total 1.50 --allow-test-set (direct, not via paid_run: test set refused by B7; Chris's go 2026-12-18, above day cap allowed) | Eval A: novelty benchmark on the test set (18 items x 3) | --max-total 1.50 hard stop | 18.7167 | pending | pending | pending | pending |

Note: Dec 15's day sum is already above the $0.50 day cap (all on Chris's go, before the
wrapper existed). Whether these count toward the $3.00 total is Chris's call; counted here.
