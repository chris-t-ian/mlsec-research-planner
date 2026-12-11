# Handoff: MLsec Research Planner (Sprint 3 submission)

Status as of 2026-12-11 evening (Day 4). The orchestrator (section 9) runs the streams. All stream work so far is merged into main except stream-a's "judge retry carries the previous answer" task (in progress). Worker bake-off done; main and judge models chosen; judge.md v1.3 and contracts 1.0.5 on main. Source of truth for the design: Claude Doc "MLsec Research Planner: Project Overview (Draft)" https://claude.ai/artifact/1XzbQTLkvr9DdXrmpiJPZi (this file is the condensed version). Current repo state: section 8. Orchestrator: section 9 and `docs/orchestrator/log.md`.

## 1. Context

- Owner: Chris.
- Purpose: course submission. Deadline Dec 23, 2026, graded through a **live walkthrough** (no demo video). Target: finished by Dec 20; Dec 21 to 22 are buffer and rehearsal only. Requirements: see project doc "Submission Requirements and Evaluation Criteria". Bonus needs 2 medium + 1 hard optional task.
- Later use (separate from this submission): the tool should support follow-up research on mech-interp security (SAEs). This project builds the tool, not that research.
- Constraints: 2017 Intel MacBook, CPU only, no GPU (renting possible later). OpenRouter key belongs to an organization with a **model allowlist guardrail Chris cannot edit** (section 3, Models). torch 2.2.x is the last official Intel macOS wheel. Do NOT update macOS before submission. git on the Mac is older than 2.22: `git branch --show-current` does not exist, use `git rev-parse --abbrev-ref HEAD`; never `git -C`. Shell is bash (`~/.bash_profile`).
- Previous project to reuse: https://github.com/chris-t-ian/MLsec-Research-Assistant (LangGraph + Chainlit, hybrid RAG with Chroma + BM25 + reranker, arXiv LaTeX ingest, spotlighting, canary tokens, claim verification, core never imports Chainlit, Pydantic at boundaries, `*Deps` injection, uv + just).

## 2. What it is

A LangGraph agent that takes an ML security research idea, maps prior work, gives a quote-backed novelty verdict ("already done" / "partially done" / "no prior work found among N papers judged", never "novel") and designs an experiment as a validated YAML config for a hand-written, tested runner. No LLM-generated code is ever executed.

## 3. Decisions made (do not reopen without reason)

| Topic | Decision |
| --- | --- |
| Name | MLsec Research Planner. Repo `chris-t-ian/mlsec-research-planner`, package `mlsec_planner` |
| Graph | Planner, Gate 1 (HITL), Literature workers, Novelty judge, Experiment designer, Critic, Gate 2 (HITL), Writer, Budget guard |
| Loops | Literature loops until saturation or budget (saturation loop `after_merge` implemented). "Already done" verdict returns to Gate 1 (refine / continue / stop), Planner gets closest_work, max 2 pivots. Gate 1 "continue" after "already done" means "design anyway" (needed for the Gen-LRA sanity case). Critic and Gate 2 can return the config to the designer: MAX_REVISIONS = 2, one counter shared by critic redesigns and Gate 2 revises (Chris, Dec 10) |
| Gate 1 semantics (Dec 9) | Contract actions: `continue` / `refine` / `stop` plus optional `edited_plan`. `continue` + `edited_plan` replaces the plan (topic included), no pivot. `refine` counts as a pivot only after a verdict; refine at the first Gate 1 is free. After already_done with no pivots left: Gate 1 is still shown, only continue / stop allowed; a refine (or an invalid resume value) is rejected by re-interrupting with `Gate1Request.error` (field names and messages only, never submitted values). LangGraph 1.2.24 crashes on `Command(resume=None)`: the UI must never send None |
| Gate 2 | Stays even if the plan slips. Implemented (Dec 10), with `Gate2Request.error` for rejected resume values |
| Experiment designer (Dec 9 to 10) | Node implemented behind `planner.design_enabled` (false until Chris finalises `designer.md` / `designer_user.md`). Path with design: budget_design -> designer -> critic -> (redesign or Gate 2) -> Gate 2 -> (revise or writer) |
| Parallel literature | One worker per Planner sub-question via LangGraph `Send`, max 3 (enforced in code). Each worker queries all enabled sources. Merge dedupes by ID. Split by sub-question, NOT by source. No Google Scholar. Workers are tool-calling agents (`SearchRequest` is the tool argument schema). Each worker step is budget-checked against its share of the remaining budget. Source clients are built once per run and shared by all workers |
| Sources interface | `SourceClient` protocol in `tools/sources/base.py`: `name: Source`, `search(SearchRequest) -> SearchResponse`, never raises, errors as `ToolError` in `.error`. One client instance per source, shared by all workers. Per-source `enabled` flag in settings; requesting a disabled source explicitly raises `SourceDisabledError` (a ConfigError) |
| Dedupe (Dec 9) | `tools/sources/dedupe.py`: records sharing any ID are grouped transitively (union-find). Canonical ID preference arxiv: > doi: > s2:/openalex:. Passages deduped by passage_id only; their `paper_id` is re-pointed to the canonical ID, `passage_id` and text unchanged. Deterministic order (first appearance). ID normalisation in `tools/sources/ids.py` |
| Local KB client (Dec 9) | `tools/sources/local_kb.py`: wraps `retrieve()` with `RetrievalDeps(llm=None)`; strategies with LLM stages refused at construction (no paid calls possible). IDs: `arxiv:<id without version>`; non-arXiv corpus papers `local:<slug>`. Passage IDs `<paper_id>#<section>:<chunk>`, abstracts `#abstract`. `sanitize_source_text` applied once when the Passage is built (stored = prompted = quote-checked text). Topic filter behind `sources.local_kb.topic_filter` (default false) with unfiltered fallback when results < k. Searches serialised by a lock per client, models and index loaded eagerly at construction |
| Source labels (Dec 9) | A source with at least one failed query goes only into `sources_failed`, never also into `sources_ok` |
| HTTP layer (Dec 9 to 10) | Shared per-source rate limiters, retries with backoff (jitter, honours Retry-After, limiter defers on long Retry-After), SQLite cache under `paths.cache_dir` (key strips API keys), parse before cache, demo mode (cache only, miss -> ToolError not_found). API keys are redacted from httpx/httpcore logs (`SecretRedactingFilter`, `tools/sources/_http.py`; the OpenAlex key had leaked into httpx INFO lines before Dec 10). arXiv: relaxed query fallback when the strict query returns nothing |
| Semantic Scholar access | No API key. Unauthenticated shared pool: ~1 req/s, max 3 concurrent. Optional env var `SEMANTIC_SCHOLAR_API_KEY`. **Disabled in settings.yaml since Dec 10** (`enabled: false`, frequent 429s) until a key exists. Scripts default to `local_kb,arxiv,openalex`. Tests use recorded fixtures, never the live API |
| OpenAlex access (Dec 10) | Key optional: `OPENALEX_API_KEY` sent if set, else one warning at client construction (no ToolError). Confirmed budget headers logged: `X-RateLimit-Cost-USD`, `-Remaining-USD`, `-Limit-USD`, `-Credits-Used`, `-Remaining`, `-Reset`; on 429 also `-Credits-Required` and `-Cost-Required-USD`. Abstracts rebuilt from `abstract_inverted_index` |
| arXiv rate limits | arXiv 429s are the only tool errors seen in the bake-off (all models); they depend on arXiv load, not on the model |
| Experiments | Config + runner pattern: `python run.py --config configs/<id>.yaml`, writes `runs/<id>/` (config.yaml, metrics.json, seed, git hash, run.log). Stream C merged: config loader, `compute_estimate` with injected coefficients, runner, template stubs, example configs. MIA core (`experiments/mia_gen_lra.py`) is still an interface stub (Chris) |
| Templates | 1 implemented and tested (pending Chris's core): membership inference, no-box, Gen-LRA style, on synthetic tabular data from TVAE or CTGAN on Adult (CPU). 2 as schema + stub: SAE feature manipulation on GPT-2 small (SAELens, GPU), backdoor poisoning on a small classifier |
| Schemas | Every config enforces baseline, >= 3 seeds, sample size, parameter bounds |
| Critic (Dec 10 to 11) | Table `docs/critic-checks.md` v1.1 (Chris; N1 removed). Deterministic rows Q1-Q3, B1-B3, S1, N2-N5, C1-C3, T1-T2, O1-O2 in `agent/planner/critic_checks.py`. O3 is the only LLM check (overclaiming; `critic_overclaim.md` + `_user.md`; model `models.critic`); claims must be verbatim in one design field, >= 20 chars normalised, <= 300 raw; non-verbatim claims dropped. `CriticReport.overclaim_status`: ok / failed / skipped_budget / disabled. The critic node raises without an assessment (no real route reaches it without one, D45). J1 (Dec 11): verdict vs `uncovered_dimension` conflict that survives the judge retry = warning on the assessment; interim label `CheckName.QUOTE_MATCH` with "J1:" in the text (Chris: keep for now; needs a J1 row in critic-checks.md). Startup check: critic provider prefix differs from main and worker (case-insensitive) |
| Contracts: verdict count (decision 1) | N in "no prior work found" = unique papers in `JudgeContext`. Retrieved count secondary. Failed sources listed in the label. `NO_PRIOR_WORK_FOUND` with any failed source: confidence capped at medium (validator) |
| Contracts: template selection (decision 2) | Code picks the template from `plan.topic` (`TOPIC_TO_TEMPLATE`): membership_inference -> mia_gen_lra; backdoors_hidden_objectives -> backdoor_poisoning; interpretability_robustness, latent_monitors, steering -> sae_feature_suppression; all others and None -> prose-only design. LLM never picks a template. Config schema for the LLM = `llm_json_schema()`, strict. OpenRouter calls send `provider.require_parameters: true`. Known limitation: white-box MIA idea gets the no-box template; corrected at Gate 1 to `other` |
| Quote check (decision 3, updated Dec 11) | Shared check `agent/planner/quote_check.py`, used by the judge, the critic re-check and the replay script: length first (20 to 500 chars raw; reasons "shorter than 20 characters" / "longer than 500 characters"), then `quote_matches()` (normalisation, exact substring, no fuzzy). The contract bound on `QuoteOut.quote` is only a sanity bound (1 to 2000 since 1.0.5), so a long quote no longer kills the whole answer. The judge gets at most ONE judge-level retry; its problems are quote failures, reference validation and `NoveltyOut.dimension_conflict()`. Still failing: quotes go to `failed_quotes` (reasons only in the retry text, judge event meta and critic finding, not stored); UNVERIFIED if no valid quote remains; a surviving dimension conflict keeps the verdict and is recorded (event meta, e2e JSON, critic J1). Parse failure after llm.py's parse retry -> status FAILED, no judge retry. **In progress:** the retry sends the rejected answer as an assistant message (system, user, assistant = rejected NoveltyOut JSON, user = judge_retry.md); Chris approved an additive `history` kwarg in `src/mlsec_planner/llm.py` |
| Contracts: MIA config (decision 4) | Bounds follow Ward et al. (arXiv 2508.21146): 80/10/10 split, size(S) = size(T), eval on min(1000, size(H)) members plus as many nonmembers, 5 seeds, Gen-LRA k=10 (1 to 50). n_members 250 to 40,000. Primary metrics auc, tpr_at_fpr_1e-1, tpr_at_fpr_1e-2. Rule: n_nonmembers * fpr >= 10 |
| Contracts: topic (decision 5) | `PlanOut.topic` = template key; retrieval filter only if a test shows it helps. **Trap (Stream A D10):** the worker always drops `topic` from the LLM's search arguments, so `sources.local_kb.topic_filter: true` currently has no effect; when the filter is tested, the topic must come from `plan.topic` in code, not from the LLM |
| Contracts version | v1.0.5 on main (Dec 11). 1.0.2: quote matching ignores `$`, `Gate2Request.error`. 1.0.3: `CriticReport.overclaim_status`. 1.0.4: quote length rules move into the check. 1.0.5: `NoveltyOut.uncovered_dimension` (method_family / threat_model / target / measured_quantity / none) + `dimension_conflict()`, quote sanity bound 2000, `CONTRACTS_VERSION` constant fixed (it had stayed at 1.0.2; a test now checks it against the last changelog entry). Changes only through Chris. No `from __future__ import annotations` |
| Contracts: Verdict enum | `already_done`, `partially_done`, `no_prior_work_found` (never "novel"). `PaperId` accepts `arxiv:`, `doi:`, `s2:<40 hex>`, `openalex:W\d+`, `local:[a-z0-9_-]+` |
| Models (updated Dec 11) | The OpenRouter key's organization has a model allowlist Chris cannot edit; blocked models return HTTP 404 "Model blocked by guardrail". **Main/workers: `deepseek/deepseek-v4-flash-20260423`** (bake-off, chosen on cost; list $0.09 / $0.18 per 1M). **Judge: `google/gemini-3.5-flash-lite-20260721`** ($0.30 / $2.50; judge replay). Critic (O3) and eval_judge: `google/gemini-3.1-flash-lite-20260507` ($0.275 / $1.65). `retrieval_tuning` still `deepseek-v4.1-flash-20260910`. Dec 9 baseline was main v4.1-flash, judge/critic 3.1-flash-lite. Other priced models: `openai/gpt-5.4-nano-20260317`, `z-ai/glm-5.2-20260616` (its input price $0.007/1M looks like a typo, unverified). `openai/gpt-oss-120b`, `deepseek-v4-flash-0731` and `-v4.1-flash-1017` are blocked. `planner.use_fallback_model: false`. Never `~...-latest` aliases. No google/ worker while the critic is google/ (provider check) |
| Model prices | `config/settings.yaml` `models.prices` (`usd_per_1m_in` / `usd_per_1m_out`, commented with list date). Startup fails if any configured model has no price |
| Budget | Two layers. (a) Hard stop per attempt in `llm_client.py` (`guarded_call`, `guarded_messages_call`, `guarded_node_call`): spent + worst-case attempt cost must fit; every attempt is one LLMCall, failed ones included. Prompt-token estimate: tiktoken o200k_base x `budget.token_estimate_factor` (1.25) + schema/tool JSON + output cap. (b) `budget_guard` node before each phase. All money comparisons in integer micro-dollars. `planner.run_budget_usd` 0.15 (0.90 only for the Dec 11 bake-off rerun, reset). The literature phase estimate is 3 workers x `worker_max_tool_calls` x the full `llm.max_tokens` (8192) output, so models with expensive output are refused before searching (this stopped nano and GLM in the first bake-off). Check spend with `uv run python scripts/openrouter_usage.py`; OpenRouter has billed about 55 to 70 percent of the list-price estimate so far |
| Prompts (updated Dec 11) | Chris-owned, in `src/mlsec_planner/agent/planner/prompts/`: `planner.md`, `planner_user.md`, `planner_prior_work.md`, `worker.md`, `worker_user.md` (stub), `judge.md` (v1.3), `judge_user.md` (stub), `judge_retry.md` (v1.0; Chris swaps to the "(above)" version when the retry-history task merges), `designer.md` + `designer_user.md` (stubs), `critic_overclaim.md` + `critic_overclaim_user.md` (v1.0). A file starting with "DRAFT: Chris replaces this" is a stub. All prompts are validated at graph build (`prompt_check.validate_prompts`, fails fast naming the file). Tests use fixture prompts, never the real files |
| Prompt content | Planner: sub-question facets q1 method, q2 evaluation (must name baselines), q3 setting; 2 to 4 keyword queries each; 13 topic definitions. Worker: run suggested queries, then at most 2 follow-ups. Judge v1.3: decision rules for the 3 verdicts ("exact dataset/model combination not reported separately is still already_done; partially_done only when a whole dimension is unstudied"), `uncovered_dimension` field (none goes with already_done, any other value with partially_done), quote rules (one contiguous span, 20 to 500 chars, same paper, no ellipses), reasoning max 5 sentences, "novel" banned outside quotes |
| Judge context (Dec 10 to 11) | Passages per paper ranked by reranker relevance (D25), at most 3 per paper. Papers ranked by `planner.judge_paper_ranking: score` (Chris, Dec 11: rerank too slow, 6 to 12 min CPU per run on the Mac). `judge_max_papers: 30` (Chris, by rule from the ranking replay). Known cost: in dev-02 and dev-05 the expected paper is retrieved but ranked out of the top 30 (rerank fixed dev-02 in 5 of 5 replayed runs) |
| Writer | Deterministic, no LLM. Assembles ResearchReport and renders Markdown (`report_markdown.py`) |
| Failure logging (Dec 9) | When a node fails, `guarded_node_call` logs the cause as a warning with API keys removed (no contract change) |
| Checkpoint serializer | `JsonPlusSerializer(allowed_msgpack_modules=checkpoint_allowlist())`, tests with `LANGGRAPH_STRICT_MSGPACK=true`, SQLite checkpointer required by `build_graph`. Pre-1.0.5 checkpoints still load (old judgement comes back as a dict) |
| Eval | DeepEval: faithfulness, contextual precision, G-Eval verdict rubric, tool correctness. Novelty benchmark (~20 ideas, 5 dev), ablations agent vs pipeline and 1 vs 3 workers, critic eval on planted errors, bootstrap CIs. Log judged vs retrieved IDs (already in state) |
| Novelty benchmark format | `benchmarks/novelty/dev.yaml` (Chris-owned, never edited by Claude Code). Scoring: verdict in acceptable_verdicts AND at least one expected_id cited with a verified quote. Not enforced yet: dev-04's "partial only if citing a neighbor" comment. Runs ending without a verdict because of judge validation count as judge failures, not against the worker model (Dec 11) |
| Chunking | bge-small-en-v1.5 tokenizer, chunk 400 / overlap 60, reranker 512. Judge sees at most 3 passages per paper (`max_chunks_per_paper`); re-tune is an open point, change it separately from prompt changes |
| Observability | Langfuse Cloud free tier. tiktoken cache: `TIKTOKEN_CACHE_DIR=$HOME/.cache/tiktoken` in `~/.bash_profile`, o200k_base downloaded (needed for offline demo mode) |
| Working mode with Claude Code (Dec 9) | Parallel streams in git worktrees, coordinated by one orchestrator session (section 9). Stream sessions stop only for: (a) contracts.py change, (b) Chris-owned content (prompt text, ground truth, thresholds, experiment logic), (c) missing dependency from another stream, (d) tests failing that cannot be fixed within the do-not-touch list. Other ambiguities: decide, log in `docs/decisions/stream-<X>.md`, continue. Reports in <= 15 lines. Rebase a worktree only when its session is stopped. No parallel implementation subagents inside one stream |

## 4. Open points

Next steps in order (orchestrator):
- [ ] stream-a: judge retry with the previous answer (`llm.py` history kwarg) + 2 test follow-ups -> review -> merge. Then Chris commits the "(above)" `judge_retry.md`
- [ ] Judge replay (paid, cap $0.35): judge.md v1.3 x gemini-3.5-flash-lite, dev-01 x 7 contexts x 3 repeats + dev-03 and dev-04 x 3. Pass: dev-01 >= 70 percent already_done, dev-03 always partially_done, no dimension conflict surviving the retry. Dry run first, usage check before and after

Chris:
- [ ] J1 row in `docs/critic-checks.md` (proposal: "J1 | verdict and uncovered_dimension still contradict after the retry | warning | assessment | judge v1.3"); dedicated `CheckName` member later, optional
- [ ] Designer prompts `designer.md` / `designer_user.md` final, then `design_enabled: true`
- [ ] Stub prompts `judge_user.md`, `worker_user.md` (remove DRAFT line)
- [ ] New paid-run cap for e2e runs after the prompt changes
- [ ] Run `scripts/record_source_fixtures.py` and commit the fixtures (3 tests skipped until then); run the Stream B local-KB integration test once (query "likelihood ratio membership inference synthetic data" must return arxiv:2508.21146)
- [ ] MIA core in `experiments/mia_gen_lra.py`; `compute_estimate` coefficients; SAE example config
- [ ] Ground truth: dev-03 (2505.16004 expected vs neighbor), dev-05 topic; dev-01 (no retrieved passage of 2508.21146 mentions Adult in any of 8 bake-off runs); dev-02 (single expected id; judges cite 2603.02219 / 2602.11388 instead); whether dev-04's neighbor condition becomes a scoring rule; consider 1 to 2 simpler already_done ideas
- [ ] Verify the GLM input price ($0.007/1M) or drop GLM from prices
- [ ] Explain the $0.39 OpenRouter usage between the bake-off rerun and the first judge replay (Dec 11) that no orchestrator run caused
- [ ] Remaining 15 benchmark ideas (test set) by Days 11 to 12; dev-04 Google Scholar cited-by check of Hilprecht before the Day 11 freeze
- [ ] Corpus count: recount (`grep -c arxiv_id data/papers.yaml`) before quoting numbers in the walkthrough
- [ ] Optional: `filterwarnings = ["ignore::DeprecationWarning:traceloop.*"]` in pyproject

Engineering, not yet tasked:
- [ ] Cheaper paper ranking for the judge context (e.g. rerank only the top 40 to 60 papers by score, or only the best 1 to 2 passages per paper); measure with the offline replay on the bake-off runs before switching
- [ ] Reviewer lows: deps.py:111 docstring; arXiv "no terms left" test; stream-b expired cache entry test; parse failure + 429 test; nested gate error dedupe; report shows the unrevised design after a mid-revision stop; D47 exact-boundary test, stop_reason "done" on a mid-block exception, bare assert under -O; redaction misses a second param after ";" (`_http.py:53`); legacy clients (`tools/semantic_scholar.py`, `ingest/arxiv_fetch.py`) unfiltered
- [ ] Re-tune retrieval (top_k, max_chunks_per_paper) after the prompts are stable; only strategies without LLM query translation
- [ ] Topic filter test (with topic from `plan.topic` in code, see D10 trap)
- [ ] Days 6 to 7: time TVAE/CTGAN fits on the Mac; check Synthcity with torch 2.2 on Intel macOS

Model selection milestones:
- [x] Days 4 to 5: worker bake-off (Dec 10 to 11) -> deepseek-v4-flash (section 8)
- [x] Judge model check by replay (Dec 11) -> gemini-3.5-flash-lite + judge v1.3; confirmation replay pending (above)
- [ ] Day 8 (Dec 15): critic model check on planted errors
- [ ] Day 11 (Dec 18): freeze all model IDs before the first eval run

## 5. Plan and ownership

Rule: Chris owns everything that defines correctness (ground truth, experiment logic, prompts, thresholds, design decisions). Claude Code writes plumbing, boilerplate and tests from specs. Every diff touching a runner or the critic gets reviewed line by line. Claude (chat) may draft prompts; Chris reviews and commits them.

| Days | Chris | Claude Code |
| --- | --- | --- |
| 1 to 2 (Dec 8) done | Environment, papers, contracts, CLAUDE.md | Repo copy, cleanup, ingest, skeletons, budget layers |
| 3 to 5 (Dec 9 to 12) | Prompts (planner, judge v1.3, critic overclaim), critic table, bake-off decisions (done); judge confirmation replay, designer prompts | Streams A/B/C merged; A2 (designer, critic, Gate 2, writer, saturation loop) done; bake-off + replay scripts done; retry history in progress |
| 6 to 7 (Dec 13 to 14) | Write or verify MIA core, sanity tests, schema bounds | Stream C follow-ups (launcher notebook), fixtures, retrieval/ranking follow-ups |
| 8 to 9 (Dec 15 to 16) | Critic thresholds review, **critic model check**, gate UX | Stream D UI from Day 8 |
| 10 (Dec 17) | Click through UI, pick demo cases | Chainlit tabs, progress events, demo-mode cache; remove legacy Q&A path |
| 11 to 12 (Dec 18 to 19) | **Freeze model IDs first**, benchmark test set + labels, planted errors | Eval runner, DeepEval tests, bootstrap CIs, plots, Langfuse |
| 13 (Dec 20) | Technical decisions, limitations, final review, walkthrough script | README draft, commands table, cleanup |
| Dec 21 to 22 | Buffer, rehearse (demo-mode fallback) | Only bug fixes |

The project is about one to two days ahead of the original table on the agent side; the MIA core and the designer prompts are the critical Chris items. Cut order if late: stub templates, then DeepEval QA metrics. Gate 2 stays.

**Walkthrough material collected so far:** model choice constrained by an org guardrail, switch was a one-line config change; budget guard per attempt incl. the float-rounding bug found by a test; parallel-worker race condition in the local KB found by the first real run; dev-01 debugging story (missing evidence -> planner q2 evaluation facet -> judge strictness rule -> uncovered_dimension field); verdict wording "no prior work found among N judged" instead of "novel"; API key leaking into httpx logs found by a reviewer and fixed by a redaction filter; bake-off where the budget guard (not the models) stopped two candidates, found by reading the run state; rerank vs score ranking measured offline, rejected for CPU time; judge failures separated from worker failures; quote length moved from the schema into the check so one long quote no longer loses a run. Edge cases: white-box MIA corrected at Gate 1; dev-02 / dev-03 partially done with the open part named.

## 6. Parallel development

- Worktrees: `../mlsec-planner-A` (branch stream-a), `../mlsec-planner-B` (stream-b), `../mlsec-planner-C` (stream-c). Each worktree has its own `.venv` (verify `mlsec_planner.__file__` points into the worktree). Symlinks to main: `.env`, `data/index`, `data/raw`, `data/processed`; listed in `.git/info/exclude`. `data/cache` is per worktree. Never run `just ingest` from a worktree.
- Directory ownership: A `agent/`; B `tools/sources/`; C `experiments/`, `run.py`, `configs/`; D `app/` (from Day 8); E eval (from Day 10). Scripts in `scripts/` are assigned per spec. `contracts.py` only through Chris. `src/mlsec_planner/llm.py` belongs to no stream: changes only with Chris's approval (granted once, Dec 11, for the `history` kwarg). Shared config: A adds keys under `budget:` / `planner:`, B under `sources:`; on conflicts keep both blocks.
- Merge flow: stream reports -> reviewer -> orchestrator merges into main with `--no-ff` after `uv run just test` -> other worktrees fast-forward onto main only when their session is stopped.
- Hardware: at most 2 stream subagents at once on the Mac.

## 7. How the next chat should work

- With the orchestrator running (section 9), the chat is for decisions Chris owns: contract changes, prompts, ground truth, model choice, bake-off interpretation, walkthrough. Chris pastes the orchestrator's escalations, not every report.
- Remind Chris of the model selection milestones when the day starts.
- Ground truth is Chris-owned: Claude proposes and searches, Chris confirms. Google Scholar checks stay with Chris.
- Style: direct answer first, bullets, no filler, flag uncertainty, push back on weak ideas, never use the long dash as punctuation.

## 8. Repo state (Dec 11 evening)

- Main: last code merge 3373b62 (dimension conflict retry, critic J1, replay `--repeats`). Tests: 1589 passed, 3 skipped (fixtures), 6 deselected, 1 xfailed. Contracts 1.0.5. Clean.
- Running: stream-a, judge retry with the previous answer (spec `docs/orchestrator/specs/2026-12-11-stream-a-retry-history.md`). stream-b and stream-c idle, at main.
- Decisions: stream-A D1 to D49 plus Dec 11 entries (quote check, dimension conflict, J1) in `docs/decisions/stream-A.md`; stream-B in `docs/decisions/stream-B.md`.
- Scripts:
  - e2e: `uv run python scripts/run_planner_e2e.py --idea-id dev-0X --budget 0.10 --auto-gate1 approve --sources local_kb,arxiv,openalex` (writes `runs/e2e/<timestamp>.json`, incl. `dimension_conflict`)
  - bake-off: `scripts/run_bakeoff.py` (repeat-major rounds, idea blocks, block cap check, `--dry-run`, `--summarize-only DIR`)
  - offline judge-context ranking replay: `scripts/replay_judge_context.py` (no LLM)
  - judge replay on stored contexts: `scripts/replay_judge.py --context <checkpoint> --config <judge.md>:<model> --max-total <usd> [--repeats N] [--dry-run]` (opens checkpoints read-only)
  - spend: `uv run python scripts/openrouter_usage.py`
- OpenRouter usage: $16.76 of the key's $20 limit after the Dec 11 judge replay (about $3.24 left).

Bake-off (Dec 10 to 11, 10 runs per model, sources local_kb, arxiv, openalex; details `docs/proposals/2026-12-10-bakeoff-results.md`):

| model | schema failures | expected paper retrieved | mean cost/run | verdict | citation score | judge failures |
| --- | --- | --- | --- | --- | --- | --- |
| deepseek-v4.1-flash (control) | 0 | 6/8 | $0.021 | 6/10 | 4/10 | 0 |
| **deepseek-v4-flash (chosen)** | 0 | 7/8 | $0.015 | 6/9 | 3/9 | 1 |
| gpt-5.4-nano (reasoning low) | 0 | 8/8 | $0.027 | 7/10 | 4/10 | 0 |
| glm-5.2 | 0 | 8/8 | $0.043 | 5/9 | 2/9 | 1 |

Findings: model differences are within noise except cost. The real losses are upstream or in the judge: dev-01 expected paper at rank 1 to 2 with verified quotes but judged partially_done (no retrieved passage mentions Adult); dev-02 / dev-05 expected paper retrieved but ranked out of the judge's top 30; both judge failures were quotes over 500 chars (fixed by the quote check).

Judge replay (Dec 11, single shot on stored contexts; details `docs/proposals/2026-12-11-judge-replay.md`):

| config | dev-01 already_done | dev-03 | notes |
| --- | --- | --- | --- |
| judge v1.2 x 3.1-flash-lite | 1/7 | partially ✓ | 2 answers with "Uncovered dimension: none" but partially_done |
| judge v1.2 x 3.5-flash-lite | 4/7 | partially ✓ | dev-02 and dev-05 -> no_prior_work_found (expected paper not in context) |
| judge v1.1 x 3.5-flash-lite | 2/7 | partially ✓ | 1 answer lost to a quote over 1000 chars |

Earlier e2e results (Dec 9, local KB / sources wiring): `docs/proposals/2026-12-09-e2e-dev01-dev03.md`. Ranking replay: `docs/proposals/2026-12-10-judge-paper-ranking-replay.md`.

## 9. Orchestrator

One Claude Code orchestrator session coordinates stream-a (graph), stream-b (sources), stream-c (experiments) and a read-only reviewer. Loop: spec in `docs/orchestrator/specs/<date>-<stream>-<slug>.md` -> stream subagent in its worktree (background, max 2 at once) -> reviewer on the commit range (MERGE / FIX FIRST / ESCALATE) -> merge `--no-ff` only on MERGE + green worktree tests + clean main -> `uv run just test` on main (red -> revert and escalate). Everything is logged in `docs/orchestrator/log.md`; data and drafts for Chris go to `docs/proposals/`. The orchestrator never edits contracts.py, prompts, benchmarks, CLAUDE.md, this file, model IDs, prices or thresholds; never pushes, deletes branches or worktrees, or rewrites main history; never runs `just ingest`, index rebuilds or `record_source_fixtures.py`; never reads `.env`. Paid runs only with an explicit cap from Chris, with an OpenRouter usage check before and after. Setup, agent files and kickoff prompt: project doc `claude/orchestrator-setup.md`.
