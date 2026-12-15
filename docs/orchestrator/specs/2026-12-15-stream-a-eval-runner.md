# Spec 2026-12-15 stream-a: benchmark eval runner (plumbing for Dec 18 to 19)

Source: handoff Eval row (novelty benchmark, bootstrap CIs) and the Dec 12 plan (eval runner by
Dec 18 to 19, when Chris writes the test set). Free plumbing; every real run needs Chris's go.
Start this after the add-passages spec (2026-12-15-stream-a-judge-replay-add-passages.md) is
committed.

Hard rules:
- No real LLM or network call. Run scripts only with --dry-run.
- Never read, open, print or list the contents of benchmarks/novelty/test*.yaml or
  benchmarks/novelty/critic/planted_o3_heldout.yaml. Tests use benchmarks/novelty/dev.yaml or
  synthetic fixtures. Chris runs the test set himself.
- The agent sees only agent_input(item) (idea text). Labels, notes, expected ids never reach the
  graph, the prompts or the run's LLM calls.
- Do not touch contracts.py, prompts, settings, model IDs, benchmarks/.
- Do not refactor run_bakeoff.py's behaviour; reuse its functions (import, or move shared code
  into a module with bake-off tests unchanged and green).

## Part 1: Gate 2 auto-answer (needed first; design_enabled is now true)
Since c2c5c29 the graph reaches the designer, critic and Gate 2. scripts/run_planner_e2e.py and
scripts/run_bakeoff.py handle only Gate 1. Add an automatic Gate 2 answer:
- run_planner_e2e.py: `--auto-gate2 approve` (otherwise ask on the terminal, like Gate 1).
- Shared helper used by the e2e script, the bake-off and the eval runner. "approve" ends at
  the writer. Revise is not automated.
- e2e output (JSON/MD) additionally holds: design status, config template and schema
  validity, critic report (per check: status; O3 overclaim_status and finding count),
  number of designer revisions, Gate 2 reached yes/no.
Tests: fake graph or fake LLM: a run that reaches Gate 2 is resumed with approve and ends;
a run that ends before Gate 2 (already_done + stop) still works; bake-off tests unchanged.

## Part 2: scripts/run_eval.py

    uv run python scripts/run_eval.py --benchmark <yaml> --repeats N --budget-per-run 0.15 \
        --max-total 2.00 [--ideas id,...] [--sources local_kb,arxiv,openalex] [--out DIR] \
        [--seed 0] [--dry-run] [--summarize-only DIR]

- Runs the full graph with the models from settings (no overrides), Gate 1 approve, Gate 2
  approve, idea-major order (all repeats of an item together), one JSON record per run, a
  checkpoint per run, to runs/eval/<timestamp>/ (git-ignored).
- Same safety as the bake-off: everything validated before the first call, worst-case
  pre-check against --max-total, stop before a run that would exceed it, --dry-run makes no
  LLM or network call, --summarize-only rebuilds the summary from stored records.
- Per run record: item id, repeat, status, verdict, acceptable yes/no, uncovered_dimension,
  dimension conflict, quote failures, expected ids in merged literature / in judge context /
  cited in a quote, design reached, template, config schema-valid, critic per check status,
  O3 status + finding count, Gate 2 reached, cost (per node like the bake-off), latency, errors.
  Judge failures counted as in the bake-off (not in the accuracy denominator, listed).
- Summary (Markdown + JSON): per item the rates; overall verdict accuracy, expected-paper
  retrieval rate, citation rate, design-reached rate, mean cost, each with a 95 % bootstrap
  CI.
- Bootstrap: a pure function in src/mlsec_planner/benchmark/ (new module, e.g. stats.py; note
  in the decision log that it is outside agent/), seeded. Cluster bootstrap: resample items
  with replacement, then runs within each chosen item; 2000 resamples default; percentile CI.
  Report n items and n runs next to every CI. With fewer than 2 items say "no CI" instead of
  a number.
- Benchmark path guard: refuse a benchmark file whose name starts with "test" unless
  `--allow-test-set` is given. Without the flag print only "test set: run by Chris with
  --allow-test-set". Never load it in tests (use a synthetic file named test_fixture.yaml in
  tmp_path to test the guard).

Tests (offline, fake wiring like the bake-off tests): records from a fake run; accuracy with
acceptable_verdicts; judge failure excluded; bootstrap: deterministic with seed, CI contains
the point estimate, degenerate cases (1 item, all equal values); budget stop; --dry-run makes no
call; test-set guard; agent input contains no label (assert on what the fake graph receives);
summarize-only.

Out of scope (report what exists, do not build): ablations agent vs pipeline and 1 vs 3
workers (say whether a worker-count setting exists), DeepEval metrics, the critic planted-error
eval (scripts/replay_critic_o3.py already covers it).

Done = uv run just test green; report in <= 15 lines (commit range, files, tests, the --dry-run
output for dev.yaml with --repeats 3, open issues); decisions in docs/decisions/stream-A.md.
