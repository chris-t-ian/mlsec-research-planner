# MLsec Research Planner

> **Work in progress: not usable yet.** The planner graph described below is being built.

Builds on [MLsec-Research-Assistant](https://github.com/chris-t-ian/MLsec-Research-Assistant).

A LangGraph agent for ML security research ideas. It takes an idea, maps prior work, gives a
quote-backed novelty verdict ("already done", "partially done" or "no prior work found in
N sources") and designs an experiment as a validated YAML config for a tested runner.
It reuses the predecessor's hybrid RAG, arXiv LaTeX ingest, spotlighting, canary tokens and
claim verification.

## Setup (works today)

Requirements: [uv](https://docs.astral.sh/uv/) and git. `just` is a dev dependency, so
`uv run just …` needs nothing else.

```bash
git clone https://github.com/chris-t-ian/mlsec-research-planner.git
cd mlsec-research-planner
uv run just setup         # install; creates .env from .env.example if missing
uv run just test          # ruff + unit tests (network calls are mocked)
uv run just corpus        # download the papers in data/papers.yaml (1 arXiv request / 3 s)
uv run just ingest        # parse, scan, chunk and index them
```

Fill in `.env` (see `.env.example`) before using anything that calls OpenRouter.

## Documentation

- `CLAUDE.md`: project rules and target architecture.
- `docs/cleanup-proposal.md`: inherited modules and what was removed (the legacy Q&A path was
  removed on 2026-12-14; see `docs/proposals/2026-12-14-legacy-removal-plan.md`).
- `docs/legacy-README.md`: the predecessor's README (setup details, design notes, eval results).
  It describes the old Q&A app, not this project.
