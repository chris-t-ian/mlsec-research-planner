# MLsec Research Planner

A LangGraph agent for ML security research ideas. You give it an idea; it maps prior work,
gives a quote-backed novelty verdict and designs an experiment as a **validated experiment
plan**: a schema-validated YAML config plus a design text, shown as an Experiment Card for
your approval. Experiments are planned, not executed (see Limitations).

Builds on [MLsec-Research-Assistant](https://github.com/chris-t-ian/MLsec-Research-Assistant), whose
hybrid RAG, arXiv LaTeX ingest, spotlighting and canary tokens it reuses.

## What it does

```
idea -> Planner -> Gate 1 (you) -> Literature workers (up to 3, in parallel)
     -> Novelty judge -> [targeted in-paper search -> judge again]
     -> Experiment designer -> Critic -> Gate 2 (you) -> Writer (Markdown report)
```

- **Planner** restates the idea as one claim, splits it into up to 3 sub-questions
  (method, evaluation, setting) with search queries, and names the concrete targets
  (datasets, models) the idea mentions.
- **Gate 1** shows the plan; you continue, refine the idea or stop. After an "already done"
  verdict you can refine (up to 2 pivots), stop, or continue to design anyway.
- **Literature workers** search a local corpus (hybrid dense + BM25 over 262 indexed papers),
  arXiv and OpenAlex through rate-limited, cached wrappers.
- **Novelty judge** answers with exactly one of: *already done*, *partially done*, or
  *no prior work found among N papers judged*. It never says "novel". Every verdict cites
  quotes that are checked to occur verbatim in a retrieved passage; a verdict without a
  verified quote is marked UNVERIFIED. It tests four dimensions (method family, threat
  model, target, measured quantity) and names the one that is not covered.
- **Targeted search**: if the uncovered dimension is the target, the agent searches inside
  the closest papers for the target names from your idea and lets the judge look again once.
- **Designer** picks a template by code (MIA on synthetic tabular data, SAE feature
  suppression, backdoor poisoning, or prose-only) and fills a config that must pass the
  template's schema bounds.
- **Critic** runs deterministic checks (quotes, baseline, seeds, sample size, budget,
  template status) and one LLM check for overclaiming, with a different model family than
  the workers. Design blockers send the plan back to the designer (up to 2 revisions).
- **Gate 2** shows the Experiment Card; you approve, ask for a revision or stop.
- A **budget guard** checks every LLM phase against the run budget before it starts.

## Setup

Requirements: [uv](https://docs.astral.sh/uv/) and git. `just` is a dev dependency, so
`uv run just ...` needs nothing else. Tested on an Intel Mac, CPU only.

```bash
git clone https://github.com/chris-t-ian/mlsec-research-planner.git
cd mlsec-research-planner
uv run just setup      # install; creates .env from .env.example if missing
uv run just corpus     # download the papers in data/papers.yaml (1 arXiv request / 3 s)
uv run just ingest     # parse, scan, chunk and index them
uv run just check      # configuration, secrets and index check
uv run just app        # web UI on http://localhost:8000
```

Fill in `.env` (see `.env.example`) before anything that calls OpenRouter. Model IDs are
pinned in `config/settings.yaml`.

## Commands

| Command | What it does | Cost |
|---|---|---|
| `uv run just test` | ruff + unit tests (no network, fakes and recorded fixtures) | free |
| `uv run just app` | Chainlit UI with Gate 1, Gate 2 and the Experiment Card | paid per run |
| `LLM__REPLAY_MODE=replay SOURCES__DEMO_MODE=true uv run just app` | offline demo from recorded LLM and source responses | free |
| `uv run python scripts/run_planner_e2e.py --idea-id dev-01 --budget 0.15 --auto-gate1 approve --auto-gate2 approve` | one end-to-end run on a benchmark idea | paid |
| `uv run python scripts/run_eval.py --benchmark benchmarks/novelty/dev.yaml --repeats 3 --budget-per-run 0.15 --max-total 2.00 --dry-run` | benchmark eval with bootstrap CIs (drop `--dry-run` to run) | paid |
| `uv run --group eval python scripts/plot_eval.py --run-dir runs/eval/<stamp>` | figures (SVG + PNG) from a stored eval run; `--compare A B --labels ...`, `--critic FILE` | free |
| `uv run --group eval python scripts/run_deepeval.py --run-dir runs/eval/<stamp> --max-total 0.30 --dry-run` | DeepEval faithfulness and contextual precision on a stored eval run (drop `--dry-run` to run) | paid |
| `uv run python scripts/replay_judge.py ... --dry-run` | judge only, on stored contexts | paid |
| `uv run python scripts/replay_critic_o3.py ... --dry-run` | overclaim check on planted errors | paid |
| `uv run just app` with `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` in `.env` | Langfuse tracing of each run (nodes, LLM calls, tokens; secrets masked; off in demo mode and for test-set evals; `--no-trace` in the scripts) | free tier |
| `uv run python scripts/openrouter_usage.py` | key usage and limit | free |

## Security

- Retrieved paper text and API responses are untrusted data: they reach a model only inside
  spotlighted delimiters, never as instructions.
- Search arguments never come from retrieved text; the target names for the targeted search
  are kept only if they occur in the user's idea.
- No LLM-generated code is executed. Configs are validated plans; the runner refuses
  templates that are not runnable.
- User-facing errors and progress text are sanitised (no stack traces, keys or prompts).

## Limitations

- **Experiments are planned, not executed.** The design stage ends with a validated plan.
  All templates are marked not runnable; the runner is plumbing for later work. Without
  compute coefficients the critic's budget check warns on every card (no compute estimate).
- **Small corpus and free-tier sources.** The local corpus has 262 papers; Semantic Scholar
  is disabled. A verdict covers only the papers the agent retrieved and judged, which is why
  the wording is "among N papers judged".
- **Retrieval decides the verdict.** On the known-answer case (dev-01) the deciding evidence
  (the dataset table of the closest paper) was in the corpus but never retrieved by the
  workers' method-level queries, so the judge correctly said "partially done" for what it
  saw. The targeted in-paper search addresses this for named targets; ideas whose targets
  are not named, or whose closest paper is only available as an abstract, are not covered.
- **The overclaim check over-flags hedged text.** On the planted-error dev set the critic
  model catches 18 of 21 planted overclaims but also flags carefully hedged twins of them
  (7 of 21). Three prompt revisions traded one error for the other; the shipped prompt was
  kept. Critic findings are warnings for the human at Gate 2, not automatic rejections.
- **Small benchmark.** 5 dev ideas were used for development and tuning; reported results
  come from a separate test set and a held-out planted-error set, each small, so confidence
  intervals are wide.
- **LLM grading is supplementary.** Reported metrics are deterministic (verdict against
  labels, expected paper retrieved and cited, quote validity). DeepEval on the dev eval run
  (5 ideas x 3 runs, grader claude-haiku-5.5, a different family from judge and worker
  model) gave faithfulness 1.00 in all 15 runs and contextual precision 0.24 [95 % CI 0.10,
  0.39] (4 ideas, 12 runs). DeepEval's faithfulness only counts claims the passages
  contradict (ambiguous claims pass), so 1.00 means "no contradiction found", not "every
  claim supported"; support is what the verbatim-quote check covers. Strict scoring
  (unconfirmable claims fail) on the judge's reasoning and overlap statements against only
  the cited papers' passages gives 0.31 [0.20, 0.42] (5 ideas, 14 runs). That is a lower
  bound: the failures mix meta statements in the reasoning (verdict label, dimension names)
  with claims the cited passages do not contain. Contextual precision
  scores the order of the judge's passages (grouped per paper), not a relevance ranking. The
  grader is one small model, not calibrated against human labels.
- **Model choice is constrained** by an organisation allowlist on the OpenRouter key.

## Future work

- Execute the plans: implement and test the template runners (starting with the MIA on
  synthetic tabular data) and fit compute coefficients.
- Ablations: agent vs fixed pipeline, and 1 vs 3 literature workers (the worker count is a
  fixed contract constant today).
- Retrieval: target-aware queries for all sources, full text for external papers, and an
  evaluation of rerank / chunk diversity at larger scale.
- A larger benchmark and LLM-graded report faithfulness calibrated against human labels.

## Documentation

- `CLAUDE.md`: project rules and architecture.
- `docs/decisions/`: decision logs per stream; `docs/proposals/`: analyses behind them.
- `docs/legacy-README.md`: the predecessor's README (old Q&A app, not this project).
