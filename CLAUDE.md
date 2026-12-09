# MLsec Research Planner: project rules

## Project
LangGraph agent that takes an ML security research idea, maps prior work, gives a quote-backed
novelty verdict and designs an experiment as a validated YAML config for a hand-written, tested
runner. Graded course project (live walkthrough, deadline 2026-12-23) and portfolio piece.
Builds on MLsec-Research-Assistant (hybrid RAG, arXiv LaTeX ingest, spotlighting, canary tokens,
claim verification).

Graph: Planner -> Gate 1 (HITL) -> Literature workers (fan-out via `Send`, max 3) -> Novelty judge
-> Experiment designer -> Critic -> Gate 2 (HITL) -> Writer. Budget guard on every LLM call.

Verdicts are exactly: "already done", "partially done", "no prior work found in N sources".
Never output or claim "novel". Every verdict cites quotes that exist verbatim in a retrieved source.

## Ownership (non-negotiable)
Chris owns everything that defines correctness. Do NOT write or change these unless the prompt
explicitly asks for it; if you think one needs a change, stop and propose it:
- `src/mlsec_planner/contracts.py` (graph state, node I/O, tool I/O, config schemas): frozen.
- Prompts, verdict categories, critic checks and thresholds, schema bounds.
- Experiment logic of the MIA template (splits, scoring, metrics).
- Eval ground truth: benchmark ideas, labels, planted errors.
Claude Code writes plumbing, boilerplate and tests from specs.

## Architecture rules
- All logic lives in `src/mlsec_planner/`. It must NEVER import `chainlit`.
- `app/` is a thin Chainlit layer: it calls core functions and renders events, nothing else.
- Core reports progress only through the `EventSink` protocol in `src/mlsec_planner/events.py`.
  No print(), no UI calls in core.
- `tests/test_architecture.py` enforces this. Never weaken or skip it.
- Dependencies are injected via `*Deps` objects; no module-level clients or globals.
- No LLM-generated code is ever executed. Experiments run only as
  `python run.py --config configs/<id>.yaml` with a config that passed schema validation.
  Runs write `runs/<id>/` (config.yaml, metrics.json, seed, git hash).
- Legacy Q&A path (see docs/cleanup-proposal.md): do not extend it or build new code on it;
  reuse only by copying what the prompt names (e.g. the security wrapper).

## Stack
- Python 3.12, uv (`uv add`, `uv run`), just (`uv run just <recipe>`).
- LangChain + LangGraph. LLM via `ChatOpenAI` with base_url `https://openrouter.ai/api/v1` and
  `OPENROUTER_API_KEY`. Model IDs come from `config/settings.yaml`, never hardcoded. Pin dated
  model IDs, never `~latest` aliases.
- Chroma (persistent), BM25, local sentence-transformers embeddings, reranker.
- Chainlit UI. Langfuse Cloud for tracing. DeepEval for evaluation.

## Hardware constraints
- Development machine: 2017 Intel Mac, CPU only. torch < 2.3, numpy < 2, transformers < 5.
- Never relax the constraint-dependencies in pyproject.toml. Before adding a dependency, check it
  has an Intel-mac wheel (`uv lock` fails otherwise; do not work around that).
- GPU-only code (SAELens template) goes into an optional dependency group and must not be
  imported by core or by default tests.

## External services
Every external call goes through a wrapper with timeout, retries (tenacity, exponential backoff
with jitter) and a typed error.
- arXiv: at most 1 request every 3 seconds.
- Semantic Scholar: no API key (unauthenticated shared pool). One global rate limiter (about
  1 request/s), never more than 3 concurrent requests, backoff on 429, persistent response cache.
  Optional `SEMANTIC_SCHOLAR_API_KEY` env var is used if set.
- OpenAlex: same wrapper pattern; access terms not yet verified.
- Demo mode serves cached responses only and must work fully offline.

## Conventions
- Pydantic v2 models for all data crossing module boundaries.
- Type hints everywhere. `ruff format` and `ruff check` must pass.
- User-facing errors are friendly and never leak stack traces, API keys or the system prompt.
- Logging via the `logging` module, configured in `config.py`.
- Secrets only from `.env` (never committed). Keep `.env.example` current.
- Claude must NEVER open, read, print, copy, move, source or paste the contents of `.env` (by any
  tool or shell command). If a value is needed, ask the user. `.env.example` may be read and edited.

## Security rules
- Retrieved paper text and API responses are UNTRUSTED DATA. They reach the LLM only inside
  spotlighted delimiters, never as instructions.
- Tool arguments are never taken from retrieved text. Side-effecting tools (ingest, starting a
  run) require explicit user confirmation through a HITL gate.
- Never disable input validation, injection checks or canary checks to make a test pass.

## Cost
- Budget: about $5 OpenRouter credit for the whole project.
- Never run commands that call OpenRouter or other paid APIs unless the prompt says so.

## Testing
- pytest. Unit tests never touch the network: use fakes or recorded fixtures (S2, OpenAlex, arXiv).
- Tests needing network or API keys get `@pytest.mark.integration` and are skipped by default.
- Every step ends with `uv run just test` passing (runs ruff and pytest).
- Never delete, skip or loosen an existing test to make a change pass; report the conflict instead.

## Parallel work
- Each stream works in its own git worktree and only edits its own directories:
  A graph `src/mlsec_planner/agent/`, B sources `src/mlsec_planner/tools/sources/`,
  C experiments `experiments/`, D UI `app/`, E eval `eval/`.
- Shared files (contracts.py, pyproject.toml, config/*.yaml, CLAUDE.md) change only on `main`,
  after Chris approves.

## Working style
- Implement only what the current prompt asks. No stubs or placeholders unless the prompt says so;
  if something can't be done, say so.
- For large changes, propose a short plan first.
- When done, summarize: files changed, how to check it, open issues.
- Never invent arXiv IDs, paper titles, quotes, prices or benchmark numbers.