# MLsec Research Planner: project rules

## Project
LangGraph agent that takes an ML security research idea, maps prior work, gives a quote-backed
novelty verdict and designs an experiment as a schema-validated plan (YAML config plus design
text), shown as an Experiment Card at Gate 2. Experiments are not executed in this project; the
runner is plumbing for later. Graded course project (live walkthrough, deadline 2026-12-23) and
portfolio piece.

Graph: Planner -> Gate 1 (HITL) -> Literature workers (fan-out via `Send`, max 3) -> Novelty judge
-> Experiment designer -> Critic -> Gate 2 (HITL) -> Writer. Budget guard on every LLM call.

Verdicts are exactly: "already done", "partially done", "among N papers judged".
Never output or claim "novel". Every verdict cites quotes that exist verbatim in a retrieved source.

## Ownership and autonomy
Full rules: docs/autonomy.md (Chris-owned). It wins over this summary.
- Free: plumbing, tests, sources, ranking code, caching, UI, price updates read from the
  OpenRouter API.
- With Chris's explicit yes, done by the orchestrator on main: src/mlsec_planner/contracts.py.
- Only inside the guardrails of docs/autonomy.md sections 3 to 5, and only once Chris marked
  the section ACTIVE: tuning parameters, judge/worker/critic prompts, paid runs.
- Chris only: benchmark ideas, labels, planted errors, the test set; model IDs;
  docs/critic-checks.md; push, history, deleting branches or worktrees; budgets above the
  caps; the walkthrough story; CLAUDE.md, docs/autonomy.md, docs/handoff.md, .claude/.
  
## Architecture rules
- All logic lives in `src/mlsec_planner/`. It must NEVER import `chainlit`.
- `app/` is a thin Chainlit layer: it calls core functions and renders events, nothing else.
- Core reports progress only through the `EventSink` protocol in `src/mlsec_planner/events.py`.
  No print(), no UI calls in core.
- `tests/test_architecture.py` enforces this. Never weaken or skip it.
- Dependencies are injected via `*Deps` objects; no module-level clients or globals.
- No LLM-generated code is ever executed. Experiment configs are validated plans; run.py
  refuses templates that are not runnable.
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
- OpenAlex: same wrapper pattern.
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
- OpenRouter key with an org limit; check with `uv run python scripts/openrouter_usage.py`.
- Paid runs: docs/autonomy.md section 5. Until that section is ACTIVE, every paid run needs
  Chris's go.

## Testing
- pytest. Unit tests never touch the network: use fakes or recorded fixtures (S2, OpenAlex, arXiv).
- Tests needing network or API keys get `@pytest.mark.integration` and are skipped by default.
- Every step ends with `uv run just test` passing (runs ruff and pytest).
- Never delete, skip or loosen an existing test to make a change pass; report the conflict instead.

## Parallel work
- Each stream works in its own git worktree and only edits its own directories:
  A graph `src/mlsec_planner/agent/`, B sources `src/mlsec_planner/tools/sources/`,
  C experiments `experiments/`, D UI `app/`, E eval `eval/`.
- Shared files (pyproject.toml, config/*.yaml) change only on `main`. contracts.py:
  docs/autonomy.md section 2. CLAUDE.md: Chris only.

## Working style
- Implement only what the current prompt asks. No stubs or placeholders unless the prompt says so;
  if something can't be done, say so.
- For large changes, propose a short plan first.
- When done, summarize: files changed, how to check it, open issues.
- Never invent arXiv IDs, paper titles, quotes, prices or benchmark numbers.