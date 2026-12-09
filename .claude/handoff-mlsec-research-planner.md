# Handoff: MLsec Research Planner (Sprint 3 submission)

Status as of 2026-12-09 13:30 (Day 3: Streams A and B finished their tasks and are stopped at a clean state; nothing merged yet; next step is the orchestrator, section 9). Source of truth for the design: Claude Doc "MLsec Research Planner: Project Overview (Draft)" https://claude.ai/artifact/1XzbQTLkvr9DdXrmpiJPZi (this file is the condensed version). Current repo state: section 8. Orchestrator setup: project doc `claude/orchestrator-setup.md`.

## 1. Context

- Owner: Chris.
- Purpose: course submission. Deadline Dec 23, 2026, graded through a **live walkthrough** (no demo video). Target: finished by Dec 20; Dec 21 to 22 are buffer and rehearsal only. Requirements: see project doc "Submission Requirements and Evaluation Criteria". Bonus needs 2 medium + 1 hard optional task.
- Later use (separate from this submission): the tool should support follow-up research on mech-interp security (SAEs). This project builds the tool, not that research.
- Constraints: 2017 Intel MacBook, CPU only, no GPU (renting possible later). OpenRouter key belongs to an organization with a **model allowlist guardrail Chris cannot edit** (section 3, Models). torch 2.2.x is the last official Intel macOS wheel. Do NOT update macOS before submission. git on the Mac is older than 2.22: `git branch --show-current` does not exist, use `git rev-parse --abbrev-ref HEAD`. Shell is bash (`~/.bash_profile`).
- Previous project to reuse: https://github.com/chris-t-ian/MLsec-Research-Assistant (LangGraph + Chainlit, hybrid RAG with Chroma + BM25 + reranker, arXiv LaTeX ingest, spotlighting, canary tokens, claim verification, core never imports Chainlit, Pydantic at boundaries, `*Deps` injection, uv + just).

## 2. What it is

A LangGraph agent that takes an ML security research idea, maps prior work, gives a quote-backed novelty verdict ("already done" / "partially done" / "no prior work found among N papers judged", never "novel") and designs an experiment as a validated YAML config for a hand-written, tested runner. No LLM-generated code is ever executed.

## 3. Decisions made (do not reopen without reason)

| Topic | Decision |
| --- | --- |
| Name | MLsec Research Planner. Repo `chris-t-ian/mlsec-research-planner`, package `mlsec_planner` |
| Graph | Planner, Gate 1 (HITL), Literature workers, Novelty judge, Experiment designer, Critic, Gate 2 (HITL), Writer, Budget guard |
| Loops | Literature loops until saturation or budget (only one round implemented so far; `after_merge` still xfail). "Already done" verdict returns to Gate 1 (refine / continue / stop), Planner gets closest_work, max 2 pivots. Gate 1 "continue" after "already done" means "design anyway" (needed for the Gen-LRA sanity case). Critic and Gate 2 can return the config to the designer, max 2 revisions |
| Gate 1 semantics (Dec 9) | Contract actions: `continue` / `refine` / `stop` plus optional `edited_plan`. `continue` + `edited_plan` replaces the plan (topic included), no pivot. `refine` counts as a pivot only after a verdict; refine at the first Gate 1 is free. After already_done with no pivots left: Gate 1 is still shown, only continue / stop allowed; a refine (or an invalid resume value) is rejected by re-interrupting with `Gate1Request.error` (field names and messages only, never submitted values). LangGraph 1.2.24 crashes on `Command(resume=None)`: the UI must never send None |
| Gate 2 | Stays even if the plan slips |
| Parallel literature | One worker per Planner sub-question via LangGraph `Send`, max 3 (enforced in code). Each worker queries all sources (local KB, arXiv, Semantic Scholar, OpenAlex). Merge dedupes by ID. Split by sub-question, NOT by source. No Google Scholar. Workers are tool-calling agents (`SearchRequest` is the tool argument schema). Each worker step is budget-checked against its share of the remaining budget |
| Sources interface | `SourceClient` protocol in `tools/sources/base.py`: `name: Source`, `search(SearchRequest) -> SearchResponse`, never raises, errors as `ToolError` in `.error`. One client instance per source, shared by all workers: call `build_infra` and `build_source_clients` once per run and pass the same instances to every worker (the LocalKB lock only protects a shared client) |
| Dedupe (Dec 9) | `tools/sources/dedupe.py`: records sharing any ID are grouped transitively (union-find). Canonical ID preference arxiv: > doi: > s2:/openalex:. Passages deduped by passage_id only; their `paper_id` is re-pointed to the canonical ID, `passage_id` and text unchanged. Deterministic order (first appearance). ID normalisation in `tools/sources/ids.py` |
| Local KB client (Dec 9) | `tools/sources/local_kb.py`: wraps `retrieve()` with `RetrievalDeps(llm=None)`; strategies with LLM stages refused at construction (no paid calls possible). IDs: `arxiv:<id without version>`; non-arXiv corpus papers `local:<slug>`; currently all indexed papers are arXiv. Passage IDs `<paper_id>#<section>:<chunk>`, abstracts `#abstract`. `sanitize_source_text` applied once when the Passage is built (stored = prompted = quote-checked text). Topic filter behind `sources.local_kb.topic_filter` (default false) with unfiltered fallback when results < k. Error mapping: invalid query -> parse, missing index -> not_found, else http; all non-retryable. Concurrency: searches serialised by a lock per client, models and index loaded eagerly at construction (fix for `Cannot copy out of meta tensor` with parallel workers) |
| Source labels (Dec 9) | A source with at least one failed query goes only into `sources_failed`, never also into `sources_ok` |
| HTTP layer (Dec 9) | Shared per-source rate limiters, retries with backoff (jitter, honours Retry-After), SQLite cache under `paths.cache_dir` (data/cache, per worktree; raw response bodies + timestamp; key = source + normalised method/URL/sorted params with API keys stripped), demo mode (cache only, miss -> ToolError not_found). Factory builds them once for all workers |
| Semantic Scholar access | No API key available. Unauthenticated shared pool: ~1 req/s, max 3 concurrent. Optional env var `SEMANTIC_SCHOLAR_API_KEY` (CLAUDE.md still says `S2_API_KEY`: Chris to fix). Tests use recorded fixtures, never the live API |
| OpenAlex access (Dec 9) | Per the docs read on Dec 9: since Feb 13, 2026 every request needs a free API key (openalex.org/settings/api); `mailto` polite pool retired; without key only 100 credits/day. Env var `OPENALEX_API_KEY`; missing key -> ToolError kind `http`, non-retryable, listed as failed source. Client logs rate-limit headers (`X-RateLimit-Cost-USD` / `-Remaining-USD`, header names flagged by Stream B as unverified). Abstracts rebuilt from `abstract_inverted_index` |
| Experiments | Config + runner pattern: `python run.py --config configs/<id>.yaml`, writes `runs/<id>/` (config.yaml, metrics.json, seed, git hash). Notebooks only as launcher/analysis. Platform-neutral |
| Templates | 1 implemented and tested: membership inference, no-box, Gen-LRA style, on synthetic tabular data from TVAE or CTGAN on Adult (CPU). 2 as schema + stub: SAE feature manipulation on GPT-2 small (SAELens, GPU), backdoor poisoning on a small classifier |
| Schemas | Every config enforces baseline, >= 3 seeds, sample size, parameter bounds |
| Critic | Deterministic checks (quote match, baseline, seeds, n, budget) + LLM only for overclaiming, different model family than workers |
| Contracts: verdict count (decision 1) | N in "no prior work found" = unique papers in `JudgeContext`. Retrieved count secondary. Failed sources listed in the label. `NO_PRIOR_WORK_FOUND` with any failed source: confidence capped at medium (validator) |
| Contracts: template selection (decision 2) | Code picks the template from `plan.topic` (`TOPIC_TO_TEMPLATE`): membership_inference -> mia_gen_lra; backdoors_hidden_objectives -> backdoor_poisoning; interpretability_robustness, latent_monitors, steering -> sae_feature_suppression; all others and None -> prose-only design. LLM never picks a template. Config schema for the LLM = `llm_json_schema()`, strict. OpenRouter calls send `provider.require_parameters: true`. Known limitation: white-box MIA idea gets the no-box template; corrected at Gate 1 to `other` |
| Contracts: quote mismatch (decision 3) | Quote check in the judge node with `quote_matches()` (normalisation, then exact substring, no fuzzy). The judge gets at most ONE judge-level retry in total, whatever the reason (quote mismatch or reference validation `_refs_exist`). Still failing: quotes in `failed_quotes`; verdict UNVERIFIED if no valid quote remains; validation failure -> status FAILED, partial report, LLMCalls kept. Critic repeats the check |
| Contracts: MIA config (decision 4) | Bounds follow Ward et al. (arXiv 2508.21146): 80/10/10 split, size(S) = size(T), eval on min(1000, size(H)) members plus as many nonmembers, 5 seeds, Gen-LRA k=10 (1 to 50). n_members 250 to 40,000. Primary metrics auc, tpr_at_fpr_1e-1, tpr_at_fpr_1e-2. Rule: n_nonmembers * fpr >= 10 |
| Contracts: topic (decision 5) | `PlanOut.topic` = template key; retrieval filter only if a test shows it helps. **Trap (Stream A D10):** the worker always drops `topic` from the LLM's search arguments, so `sources.local_kb.topic_filter: true` currently has no effect; when the filter is tested, the topic must come from `plan.topic` in code, not from the LLM |
| Contracts version | v1.0.1 on main (Dec 9): `Gate1Request.error: str | None` (max 500); `ResearchPlan` comment fixed. Pending docstring nit for the next contract commit: Gate1Request.error docstring should say "refine after a verdict with pivots_left == 0". Changes only through Chris. No `from __future__ import annotations` |
| Contracts: Verdict enum | `already_done`, `partially_done`, `no_prior_work_found` (never "novel"). `PaperId` accepts `arxiv:`, `doi:`, `s2:<40 hex>`, `openalex:W\d+`, `local:[a-z0-9_-]+` |
| Models (Dec 9, forced by org guardrail) | The OpenRouter key's organization has a model allowlist Chris cannot edit; blocked models return HTTP 404 "Model blocked by guardrail". Main/workers: `deepseek/deepseek-v4.1-flash-20260910` (list $0.12 in / $0.48 out per 1M, as of 2026-12-09). Judge/critic/eval_judge: `google/gemini-3.1-flash-lite-20260507` ($0.25 / $1.50). Dated canonical slugs are accepted in API calls (verified). `openai/gpt-oss-120b`, `deepseek-v4-flash-0731` and `-v4.1-flash-1017` are blocked. `planner.use_fallback_model: false`. Never `~...-latest` aliases. Allowlisted bake-off candidates (prices and structured-output support NOT yet checked): `deepseek/deepseek-v4-flash-20260423`, `openai/gpt-5.4-nano-20260317`, `google/gemini-3.5-flash-lite-20260721`, `z-ai/glm-5.2-20260616`. Check providers with `/api/v1/models/<id>/endpoints` (structured_outputs, tools) and prices with `/api/v1/models` (`canonical_slug` field) |
| Model prices | `config/settings.yaml` `models.prices` (`usd_per_1m_in` / `usd_per_1m_out`, commented with list date). Startup fails if any configured model has no price |
| Budget | Two layers. (a) Hard stop per attempt in `llm_client.py` (`guarded_call`, `guarded_messages_call`, `guarded_node_call`): spent + worst-case attempt cost must fit; every attempt is one LLMCall, failed ones included. Prompt-token estimate: tiktoken o200k_base x `budget.token_estimate_factor` (1.25, bounds 1.0 to 4.0) + schema/tool JSON + output cap. (b) `budget_guard` node before each phase. All money comparisons in integer micro-dollars. `run_budget_usd` capped (planner config 0.15). Cost without dashboard access: `GET https://openrouter.ai/api/v1/key` (field `usage`) |
| Prompts (Dec 9) | Chris-owned, in `src/mlsec_planner/agent/planner/prompts/`: `planner.md`, `planner_user.md`, `planner_prior_work.md`, `worker.md`, `worker_user.md` (stub), `judge.md` (v1.1), `judge_user.md` (stub), `judge_retry.md` (stub). A file starting with "DRAFT: Chris replaces this" is a stub. `render_prompt` fills placeholders in one pass and refuses templates with missing placeholders. Spotlight delimiters, boundary generation and escaping stay in code. Tests use fixture prompts, never the real files |
| Prompt content v1 (Dec 9) | Planner: sub-question facets q1 method, q2 evaluation (must name baselines), q3 setting; 2 to 4 keyword queries each; 13 topic definitions. Worker: run suggested queries, then at most 2 follow-ups, stop when nothing new. Judge v1.1: decision rules for the 3 verdicts ("exact dataset/model combination not reported separately is still already_done; partially_done only when a whole dimension is unstudied"); overlap may only claim what quotes show; quote rules (one contiguous span, 20 to 500 chars, same paper, no ellipses); reasoning max 5 sentences; "novel" banned outside quotes |
| Writer | Deterministic, no LLM. Currently only assembles ResearchReport; Markdown rendering still to do |
| Failure logging (Dec 9) | When a node fails, `guarded_node_call` logs the cause as a warning with API keys removed (no contract change) |
| Checkpoint serializer | `JsonPlusSerializer(allowed_msgpack_modules=checkpoint_allowlist())`, tests with `LANGGRAPH_STRICT_MSGPACK=true`, SQLite checkpointer required by `build_graph` |
| Eval | DeepEval: faithfulness, contextual precision, G-Eval verdict rubric, tool correctness. Novelty benchmark (~20 ideas, 5 dev), ablations agent vs pipeline and 1 vs 3 workers, critic eval on planted errors, bootstrap CIs. Log judged vs retrieved IDs (already in state) |
| Novelty benchmark format | `benchmarks/novelty/dev.yaml` (Chris-owned, never edited by Claude Code). Scoring: verdict in acceptable_verdicts AND at least one expected_id cited with a verified quote |
| Chunking | bge-small-en-v1.5 tokenizer, chunk 400 / overlap 60, reranker 512. Judge sees at most 3 passages per paper (`max_chunks_per_paper`); re-tune is an open point, change it separately from prompt changes |
| Observability | Langfuse Cloud free tier. tiktoken cache: `TIKTOKEN_CACHE_DIR=$HOME/.cache/tiktoken` in `~/.bash_profile`, o200k_base downloaded (needed for offline demo mode) |
| Working mode with Claude Code (Dec 9) | Parallel streams in git worktrees, coordinated by one orchestrator session (section 9). Stream sessions stop only for: (a) contracts.py change, (b) Chris-owned content (prompt text, ground truth, thresholds, experiment logic), (c) missing dependency from another stream, (d) tests failing that cannot be fixed within the do-not-touch list. Other ambiguities: decide, log in `docs/decisions/stream-<X>.md`, continue. Reports in <= 15 lines. Rebase a worktree only when its session is stopped. No parallel implementation subagents inside one stream |

## 4. Open points

Merge order: stream-a first (it contains the micro-dollar fix for the judge budget test that still fails on stream-b), then stream-b (Stream B expects no conflicts). Both done by the orchestrator after review.

- [ ] Orchestrator: review + merge stream-a (4 fix commits aca1000, 3d3c1eb, 756319a, 283b501 on top of Tasks 1 to 7), then stream-b (397f0a3). After both: `uv run just test` on main fully green
- [ ] Stream A: wire the external sources into the workers (`build_infra` + `build_source_clients` once per run, same instances for all workers), so e2e runs use S2, arXiv and OpenAlex, not only the local KB
- [ ] Chris: run the Stream B real-index integration test once (`@pytest.mark.integration`, query "likelihood ratio membership inference synthetic data" must return arxiv:2508.21146)
- [ ] Chris: get the free OpenAlex key, add `OPENALEX_API_KEY` to `.env` in main (worktrees see it via symlink), then run `scripts/record_source_fixtures.py` and commit the fixtures (unskips 3 tests)
- [ ] Chris: decide the two OpenAlex points flagged in `docs/decisions/stream-B.md` (key really required; real rate-limit header names). One real request with the key answers both
- [ ] Rerun e2e dev-01 and dev-03 with judge v1.1. dev-01 must reach already_done; dev-03 must stay partially_done (regression check)
- [ ] Chris ground-truth checks: (1) arXiv 2505.16004 (GCG against SAE features incl. suppression) vs dev-03 `neighbor_ids` and label; (2) judge claimed 2412.09565 does not use SAE monitors, which contradicts the dev-03 notes: check whether the judge context lacked the SAE passage; (3) dev-03 topic `latent_monitors` vs `expected_topic`; (4) model stealing topic for dev-05
- [ ] Review and finalise stub prompts `worker_user.md`, `judge_user.md`, `judge_retry.md` (remove DRAFT line)
- [ ] Corpus count: index and papers.yaml have 262 papers. Recount (`grep -c arxiv_id data/papers.yaml`) before quoting numbers in the walkthrough
- [ ] CLAUDE.md (Chris, before the orchestrator starts): `S2_API_KEY` -> `SEMANTIC_SCHOLAR_API_KEY`; replace the gpt-oss dated-ID exception with the guardrail note; label wording update
- [ ] Optional: `filterwarnings = ["ignore::DeprecationWarning:traceloop.*"]` in pyproject
- [ ] Remaining 15 benchmark ideas (test set) by Days 11 to 12; dev-04 Google Scholar cited-by check of Hilprecht before the Day 11 freeze
- [ ] **Model selection milestones (do not skip):**
    - [ ] Days 4 to 5 (Dec 11 to 12): worker bake-off on the 5 dev ideas, with `use_fallback_model: false`, candidates from the allowlist only (section 3). dev-02 and dev-05 need external sources, so the bake-off waits for the source wiring in Stream A. Expected cost ~$0.015 to 0.02 per run, ~$0.30 total. Results table in `docs/` for the walkthrough
    - [ ] Day 8 (Dec 15): critic/judge model check on planted errors
    - [ ] Day 11 (Dec 18): freeze all model IDs before the first eval run
- [ ] Re-tune retrieval (top_k, max_chunks_per_paper) after the prompts are stable; only strategies without LLM query translation
- [ ] Topic filter test (with topic from `plan.topic` in code, see D10 trap)
- [ ] Days 6 to 7: time TVAE/CTGAN fits on the Mac; check Synthcity with torch 2.2 on Intel macOS
- [ ] Stream A2: designer node, deterministic critic checks + LLM overclaim check, Gate 2, Markdown writer, literature saturation loop (`after_merge`), bake-off script

## 5. Plan and ownership

Rule: Chris owns everything that defines correctness (ground truth, experiment logic, prompts, thresholds, design decisions). Claude Code writes plumbing, boilerplate and tests from specs. Every diff touching a runner or the critic gets reviewed line by line. Claude (chat) may draft prompts; Chris reviews and commits them.

| Days | Chris | Claude Code |
| --- | --- | --- |
| 1 to 2 (Dec 8) done | Environment, papers, contracts, CLAUDE.md | Repo copy, cleanup, ingest, skeletons, budget layers |
| 3 to 5 (Dec 9 to 12) | Planner and judge prompts (v1 done), test on dev ideas, **worker bake-off once external sources are wired in** | Stream A: Tasks 1 to 7 + fixes (done). Stream B: Tasks 1 to 7 + concurrency fix (done). Next: merge both, wire sources into workers, bake-off script |
| 6 to 7 (Dec 13 to 14) | Write or verify MIA core, sanity tests, schema bounds | Stream C: `run.py`, run logging, `compute_estimate`, stub templates, launcher notebook (can start now, slot is free) |
| 8 to 9 (Dec 15 to 16) | Critic checks and thresholds, **critic/judge model check**, gate UX | Stream A2: designer, critic, Gate 2, Markdown writer; Stream D UI from Day 8 |
| 10 (Dec 17) | Click through UI, pick demo cases | Chainlit tabs, progress events, demo-mode cache; remove legacy Q&A path |
| 11 to 12 (Dec 18 to 19) | **Freeze model IDs first**, benchmark test set + labels, planted errors | Eval runner, DeepEval tests, bootstrap CIs, plots, Langfuse |
| 13 (Dec 20) | Technical decisions, limitations, final review, walkthrough script | README draft, commands table, cleanup |
| Dec 21 to 22 | Buffer, rehearse (demo-mode fallback) | Only bug fixes |

The project is about one day ahead of the original table. Cut order if late: stub templates, then DeepEval QA metrics. Gate 2 stays.

**Walkthrough material collected so far:** model choice constrained by an org guardrail, switch was a one-line config change; budget guard per attempt incl. the float-rounding bug found by a test; parallel-worker race condition in the local KB found by the first real run; dev-01 debugging story (missing evidence -> planner q2 evaluation facet -> judge strictness rule); verdict wording "no prior work found among N judged" instead of "novel". Edge cases: white-box MIA corrected at Gate 1; dev-02 / dev-03 partially done with the open part named.

## 6. Parallel development

- Worktrees: `../mlsec-planner-A` (branch stream-a), `../mlsec-planner-B` (stream-b), `../mlsec-planner-C` (stream-c, to be created). Each worktree has its own `.venv` (verify `mlsec_planner.__file__` points into the worktree). Symlinks to main: `.env`, `data/index`, `data/raw`, `data/processed`; listed in `.git/info/exclude`. `data/cache` is per worktree. Never run `just ingest` from a worktree.
- Directory ownership: A `agent/`; B `tools/sources/`; C `experiments/`, `run.py`, `configs/`; D `app/` (from Day 8); E eval (from Day 10). `contracts.py` only through Chris. Shared config: A adds keys under `budget:` / `planner:`, B under `sources:`; on conflicts keep both blocks.
- Merge flow: stream reports -> reviewer -> orchestrator merges into main with `--no-ff` after `uv run just test` -> other worktrees rebase onto main only when their session is stopped.
- Hardware: at most 2 stream subagents at once on the Mac.

## 7. How the next chat should work

- With the orchestrator running (section 9), the chat is for decisions Chris owns: contract changes, prompts, ground truth, model choice, bake-off interpretation, walkthrough. Chris pastes the orchestrator's escalations, not every report.
- Remind Chris of the model selection milestones when the day starts.
- Ground truth is Chris-owned: Claude proposes and searches, Chris confirms. Google Scholar checks stay with Chris.
- Style: direct answer first, bullets, no filler, flag uncertainty, push back on weak ideas, never use the long dash as punctuation.

## 8. Repo state

Day 1 and 2 (Dec 8): see contracts and budget decisions above. Baseline before Day 3: 803 passed, 45 xfailed, 4 deselected.

Day 3 (Dec 9), as of 13:30, nothing merged or pushed since the morning:
- Main: contracts 1.0.1; merges of stream-b Tasks 1 to 2 and stream-a Tasks 1 to 7; model switch commit; prompt commits (judge v1 + v1.1, planner + worker v1). `test_phase_fits_exactly_and_not_a_cent_less[judge]` fails on main until stream-a is merged.
- stream-a: rebased onto current main, clean. Fix session commits: aca1000 (budget comparisons in whole micro-dollars), 3d3c1eb (tests use fixture prompts), 756319a (failed source listed only as failed), 283b501 (node failure cause logged as warning, keys removed). Tests: 999 passed, 24 xfailed. Decisions D1 to D21 in `docs/decisions/stream-A.md` (D20 replaces D12). Remaining xfails: after_merge + designer/critic/Gate 2.
- stream-b: finished, 397f0a3, clean, includes main up to fbd1890. Built: dedupe + ID normalisation, LocalKBClient (lock, eager loading), shared HTTP layer (rate limiters, retries, SQLite cache, demo mode, factory), S2, arXiv and OpenAlex clients, fixture-recording script (not run). Tests: 1102 passed, 1 failed (the judge budget test, fixed by stream-a), 3 skipped (waiting for recorded fixtures), 5 deselected, 17 xfailed; lint passes; no Stream B xfails left. About 35 decisions in `docs/decisions/stream-B.md`.
- e2e script: `uv run python scripts/run_planner_e2e.py --idea-id dev-0X --budget 0.10 --auto-gate1 approve` (writes `runs/e2e/<timestamp>.json`, prints plan, literature, verdict, quote checks, cost).
- e2e results so far (local KB only):

| run | verdict | expected | notes |
| --- | --- | --- | --- |
| dev-01, stub prompts | FAILED | already_done | judge stitched quotes with "...", reference validation failed |
| dev-01, judge v1 | partially_done | already_done | 2508.21146 top, quotes verified, but no DCR passage in context |
| dev-01, planner/worker v1 + judge v1 | partially_done (high) | already_done | DCR evidence now retrieved; judge rejects because TVAE/Adult is not reported separately -> judge v1.1 rule |
| dev-03, planner/worker v1 + judge v1 | partially_done (medium) | partially_done | PASS: 2412.09565 cited with verified quote; judge wrongly says no SAE monitors; 2505.16004 strong neighbour |

Cost per run ~$0.015 to 0.02 (judge ~50 to 75 percent, ~23k input tokens).

## 9. Orchestrator (next step)

One Claude Code orchestrator session replaces the manual relaying. Setup, settings, agent files and kickoff prompt: project doc `claude/orchestrator-setup.md`. Chris copies this handoff into the repo as `docs/handoff.md` (Chris-owned, read-only for Claude Code).
