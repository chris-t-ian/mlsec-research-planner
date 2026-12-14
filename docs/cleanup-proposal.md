# Cleanup proposal: inherited modules and scripts

Status: the drops approved by Chris are done; the commit is named in the Proposal column. Every
other "drop" or "replace-later" below still needs Chris's approval before it happens.

Update 2026-12-14: Chris approved removing the legacy Q&A path. All rows of that path
(agent/graph.py, agent/state.py, generation/answer.py, rag_trace.py, tools/registry.py, abtest/
except stats.py, the Q&A eval scripts and gold data, scripts/chat_cli.py, scripts/split_gold.py,
scripts/try_tools.py, app/render.py and the legacy app profile) are removed; plan and test mapping
in docs/proposals/2026-12-14-legacy-removal-plan.md, merges fc61db6, c0cd781, 41bf0b5.
matplotlib was dropped from pyproject.toml. Open: the orphaned legacy tools/ package and
security/tool_policy.py (Q4), streaming types in llm.py (Q3).

Target system (MLsec Research Planner): planner, HITL gates, literature workers (local KB +
arXiv + Semantic Scholar + OpenAlex), novelty judge, experiment designer, critic (deterministic
quote/baseline/seed checks), writer, Chainlit UI, DeepEval-based eval. Kept from the Research
Assistant: hybrid RAG, spotlighting, canary tokens, claim verification, arXiv/LaTeX ingest.

## How the columns were filled

- **Imported by**: static `import` analysis (AST) over `src/`, `app/`, `scripts/`, `eval/`.
  Paths are relative to `src/mlsec_planner/` unless they start with `app/`, `scripts/` or `eval/`.
- **Tests**: files in `tests/` that import the module directly. "(via pkg)" means the tests import
  it through the package `__init__` re-export. Modules with no row in a test file can still be
  exercised indirectly.
- **Only-here deps**: third-party imports that no other module in `src/`, `app/`, `scripts/` or
  `eval/` uses. Dropping the module would make the dependency removable from `pyproject.toml`
  only if it is also a direct dependency there; `pdfminer` (via pdfplumber) and `transformers`
  (via sentence-transformers) stay installed anyway as transitive dependencies.
- Package `__init__.py` files that only re-export are not listed separately.

## Core modules (`src/mlsec_planner/`)

| Module | Purpose | Imported by | Tests | Only-here deps | Proposal | Reason |
|---|---|---|---|---|---|---|
| `config.py` | Settings: secrets from `.env`, everything else from `config/settings.yaml`. | nearly everything | test_core_skeleton, test_security, test_hardening, + 12 more | pydantic-settings | keep | Central config; extend for new nodes, budget, S2/OpenAlex. |
| `events.py` | `EventSink` protocol for core-to-UI progress. | app via core, agent, ingest, tools, security, retrieval, generation, abtest | test_core_skeleton + 12 more | – | keep | Architecture rule; planner nodes report through it. |
| `models.py` | Pydantic models crossing module boundaries (Chunk, Citation, ToolResult, `Topic`, ...). | nearly everything | 19 test files | – | keep | Shared data types. `Topic` was extended in this branch with the 16 mech-interp categories of `data/papers.yaml` (v2). Graph/node types belong in the frozen `contracts.py`, not here. |
| `llm.py` | `ChatOpenAI` factory for OpenRouter with retries and typed errors. | agent/graph, generation, retrieval, verification, abtest, scripts/smoke_llm | test_core_skeleton, test_agent, test_generation, + 7 more | langchain-openai, openai | keep | Every LLM call goes through it; the budget guard hooks in here. |
| `auth.py` | Password check for the single demo user of the web UI. | app/main | test_persistence | – | keep | Chainlit UI stays. |
| `startup.py` | Startup checks with readable errors instead of stack traces. | app/main, scripts/check_setup | test_hardening | – | keep | Still needed; extend checks for the new services. Its user-facing text still says "research assistant". |
| `app_guide.py` | Second chat profile: small RAG over `app/help.md`, plus `/help`. | app/main, app/render | test_app_guide, test_app_render | – | done (commit eac710b) | Not in the target system; extra LLM cost and a second profile to maintain. `/help` text could move to the UI. |
| `rag_trace.py` | Data for the "How this answer was built" view from one `TurnResult`. | app/main, app/render | test_rag_trace, test_app_render | – | replace-later | Bound to the Q&A `TurnResult`. The planner needs a literature-map / node-trace view instead; parts (retrieval stages) may be reused. |
| `agent/graph.py` | Q&A LangGraph: security layer around a tool loop, answer, verify. | app/main, abtest/runner, eval/run_eval | test_agent, test_hardening, test_injection_e2e, test_abtest | langgraph | replace-later | Replaced by the planner graph (Planner -> Gate 1 -> workers -> judge -> designer -> critic -> Gate 2 -> writer). Reuse its security wrapper (input validation, injection check, canary, output filter). |
| `agent/state.py` | Session and turn models of the Q&A agent. | agent/graph, rag_trace, abtest/runner | test_agent, test_persistence, + 5 more | – | replace-later | Superseded by graph state in `contracts.py`. |
| `generation/answer.py` | Cited answer: retrieve, spotlighted prompt, stream, parse citations. | agent/graph, verification/verifier, abtest/runner, app/render, scripts/ask | test_generation, test_agent, test_injection_e2e, + 3 more | – | replace-later | Free-form Q&A answer goes away; citation parsing and prompt assembly are candidates for the novelty judge and writer. |
| `generation/prompts.py` | Prompts plus spotlighting helpers for untrusted source text. | generation/answer, agent/graph, verification/verifier, tools/base, abtest/judge | test_generation | – | keep | Spotlighting is kept. Q&A prompt texts become obsolete; prompts are Chris-owned, so new ones are his call. |
| `ingest/arxiv_fetch.py` | Download arXiv metadata, LaTeX e-print and PDF; paper-list loader. | ingest/pipeline, ingest/process, tools/*, scripts/build_corpus | test_arxiv_fetch, test_tools_arxiv, test_index, + 3 more | – | keep | arXiv ingest is kept; the 3 s arXiv limit lives here. |
| `ingest/latex_parse.py` | arXiv LaTeX tree -> structured plain text. | ingest/process, ingest/injection_scan | test_latex_parse, test_injection_scan | pylatexenc | keep | LaTeX ingest is kept. |
| `ingest/latex_utils.py` | Dependency-free helpers for scanning raw LaTeX. | ingest/latex_parse, ingest/injection_scan | – (indirect via latex_parse / injection_scan tests) | – | keep | Needed by both LaTeX modules. |
| `ingest/pdf_parse.py` | PDF fallback parser for papers without usable LaTeX. | ingest/process, ingest/injection_scan | test_chunking | pdfminer (transitive) | keep | Part of the kept ingest. |
| `ingest/injection_scan.py` | Detect hidden or AI-directed content in sources before text conversion. | ingest/process | test_injection_scan | – | keep | Security layer of the ingest. |
| `ingest/chunking.py` | Overlapping, token-bounded chunks. | ingest/index, ingest/pipeline, ingest/process, eval/tune_retrieval | test_chunking, test_index, test_injection_e2e | tiktoken | keep | Hybrid RAG is kept. |
| `ingest/index.py` | Chroma (dense) and BM25 (sparse) indexes over the same chunks. | ingest/pipeline, retrieval/*, tools/base, startup, scripts/* | test_index, test_retrieval, test_agent, + 3 more | chromadb | keep | Local KB of the literature workers. |
| `ingest/process.py` | `data/raw/<id>/` -> `data/processed/<id>.jsonl`. | ingest/pipeline, tools/arxiv_tools, scripts/ingest, scripts/process_corpus | test_chunking, test_index, test_tools_arxiv | – | keep | Used by the pipeline. |
| `ingest/pipeline.py` | One paper end to end: fetch -> parse + scan -> chunk -> index. | tools/arxiv_tools, scripts/ingest | test_index, test_agent, test_tools_arxiv, test_injection_e2e | – | keep | Side-effecting ingest behind a HITL gate. |
| `retrieval/retrievers.py` | Dense, BM25 and hybrid retrieval with own RRF. | retrieval/strategies | test_retrieval | – | keep | Hybrid RAG. |
| `retrieval/strategies.py` | Configurable strategies (`config/strategies.yaml`) and `retrieve()`. | agent/graph, generation/answer, app/main, startup, abtest, eval, scripts | test_retrieval, test_retrieval_tuning, + 5 more | – | keep | Entry point of local-KB retrieval. |
| `retrieval/rerank.py` | Cross-encoder reranking (bge-reranker-base). | retrieval/strategies, abtest/retrieval_tuning, scripts/compare_strategies | test_retrieval | – | keep | CLAUDE.md stack lists a reranker. |
| `retrieval/query_translation.py` | LLM query translation: multi-query, HyDE, decomposition. | retrieval/strategies, retrieval/retrievers | test_retrieval | – | keep (review later) | Used only by non-default strategies (`hybrid_multiquery`, `hybrid_hyde_rerank`, `full*`); the app default `baseline_dense_tuned` does not use it. Costs LLM calls; revisit once the planner's retrieval needs are known. |
| `retrieval/self_query.py` | LLM extracts metadata filters plus a cleaned query. | retrieval/strategies | test_retrieval | – | keep (review later) | Same as above: only strategies with `use_filters`. Its filters depend on `Topic`, which the corpus change touches. |
| `security/input_validation.py` | Validate and normalize user input. | agent/graph | test_security | – | keep | Security rule. |
| `security/injection_detect.py` | Prompt-injection heuristics plus optional classifier. | agent/graph | test_security, test_agent, test_injection_e2e | transformers (transitive) | keep | Security rule. |
| `security/canary.py` | Canary tokens for system-prompt leakage. | agent/graph, agent/state, security/tool_policy | test_security, test_injection_e2e | – | keep | Explicitly kept. |
| `security/output_filter.py` | Links/images in output only for allowlisted hosts. | agent/graph | test_output_filter, test_injection_e2e | – | keep | Applies to writer output. |
| `security/tool_policy.py` | Tool allowlist, per-turn limit, ingest confirmation, audit log. | agent/graph | test_security, test_agent, test_hardening, test_injection_e2e | – | keep | Basis for HITL-gated side effects; adapt to the new tool set. |
| `security/rate_limit.py` | Per-session message rate limit. | app/main | test_hardening | – | keep | UI hardening. |
| `tools/arxiv_ids.py` | Strict arXiv ID validation. | tools/*, security/tool_policy | test_tools_arxiv | – | keep | Needed by every source worker. |
| `tools/arxiv_tools.py` | arXiv search, ingest request + confirmation, BibTeX. | tools/registry, agent/graph, security/tool_policy | test_tools_arxiv, test_agent, test_injection_e2e | – | keep | arXiv literature worker; move under `tools/sources/` (stream B) when it is reworked. |
| `tools/semantic_scholar.py` | S2 Graph API wrapper: timeout, rate limit, retries, disk cache. | tools/citations, tools/base | test_tools_citation_graph, test_hardening | – | replace-later | Has a per-client interval limiter and a TTL disk cache, but CLAUDE.md now asks for one global limiter, max 3 concurrent requests, backoff on 429, optional API key (`SEMANTIC_SCHOLAR_API_KEY`, already supported). Rework under `tools/sources/`. |
| `tools/citations.py` | `citation_graph` tool via Semantic Scholar. | tools/registry, agent/graph | test_tools_citation_graph, test_hardening (via pkg) | – | keep | Citation expansion is useful for the literature map. |
| `tools/dp.py` | `dp_accountant` tool (DP-SGD privacy accounting). | tools/registry, agent/graph | test_tools_dp (via pkg) | dp-accounting | done (commit dd66465) | No node in the target graph needs it; it is the only user of `dp-accounting`. Could return if the experiment designer gets a DP-SGD template. |
| `tools/base.py` | Shared tool plumbing: `ToolDeps`, KB lookup, safe execution. | tools/*, agent/graph, security/tool_policy | test_security, test_agent, test_hardening (via pkg) | – | replace-later | Safe-execution wrapper is reusable; `ToolDeps` should follow the new `*Deps` convention. |
| `tools/registry.py` | LangChain `StructuredTool` wrappers for the Q&A agent. | agent/graph | – (only via agent tests) | – | replace-later | Tied to the Q&A tool loop; planner workers call sources directly. |
| `verification/claims.py` | Split a cited answer into checkable claims. | agent/graph, verification/verifier, app/render, eval/label_claims | test_verification | – | keep | Claim verification is kept (writer output). |
| `verification/verifier.py` | LLM judge checks each cited sentence against its chunks. | agent/graph, abtest/runner | test_verification, test_agent | – | keep | Claim verification is kept. |
| `verification/agreement.py` | Hand labels vs. judge: agreement and flag precision/recall. | eval/label_claims | test_verification | – | keep | Judge validation stays relevant; may feed the DeepEval setup. |
| `abtest/gold.py` | Gold Q&A set: schema, loading, dev/test split. | abtest/*, eval/*, scripts/split_gold | test_abtest, test_retrieval_tuning | – | replace-later | Planner eval uses benchmark ideas (Chris-owned ground truth), not Q&A gold questions. Keep until retrieval tuning is retired. |
| `abtest/records.py` | Records of one eval run (results.jsonl). | abtest/*, verification/agreement | test_abtest, test_verification | – | replace-later | Replaced by DeepEval results. |
| `abtest/runner.py` | Runs strategy x verification mode over gold questions through the agent. | eval/run_eval, eval/label_claims, eval/tune_retrieval, abtest/report | test_abtest, test_retrieval_tuning, test_verification | – | replace-later | Bound to the Q&A agent; DeepEval-based eval replaces it. |
| `abtest/judge.py` | LLM judge: key-fact coverage and correct refusals. | abtest/runner | test_abtest | – | replace-later | DeepEval metrics replace it. |
| `abtest/metrics.py` | Per-question retrieval and answer metrics. | abtest/report, abtest/retrieval_tuning | test_abtest | – | keep (review later) | Retrieval metrics (recall@k etc.) still measure the local KB. |
| `abtest/stats.py` | Bootstrap CIs and agreement statistics. | abtest/*, verification/agreement, eval/* | test_abtest | – | keep | Generic, used by agreement; reusable for new eval reports. |
| `abtest/report.py` | Summaries, summary.csv, plots. | abtest/runner, eval/run_eval | test_abtest | matplotlib | replace-later | Report format follows the new eval. Only user of matplotlib. |
| `abtest/retrieval_tuning.py` | Retrieval-only parameter grid on gold questions. | abtest/runner, eval/tune_retrieval | test_retrieval_tuning | – | keep (review later) | Documents how the default strategy was chosen; useful while hybrid RAG is tuned. |
| `export/models.py` | Conversation model for exports, (de)serialized from stored chat messages. | export/* | test_export, test_persistence (via pkg) | – | done (commit 15e1303) | Tied to `TurnResult`. `METADATA_KEY` was renamed to `"mlsec_planner"` in this branch. |
| `export/json_export.py` | JSON export of a full conversation. | export/__init__ | test_export (via pkg) | – | done (commit 15e1303) | Writer output and run artifacts replace conversation exports. |
| `export/csv_export.py` | CSV: one row per message / per citation. | export/__init__ | test_export | – | done (commit 15e1303) | No use for planner output. |
| `export/pdf_export.py` | PDF of the conversation with references. | export/__init__ | test_export | fpdf2 | done (commit 15e1303) | Could render the writer's report; otherwise drop with fpdf2. |
| `persistence/schema.py` | SQLite schema for Chainlit's SQLAlchemy data layer. | persistence/__init__ | test_persistence (via pkg) | – | keep | Chat history in the Chainlit UI. |

## Scripts (`scripts/`)

| Script | Purpose | Referenced by | Tests | Only-here deps | Proposal | Reason |
|---|---|---|---|---|---|---|
| `build_corpus.py` | Download papers in `data/papers.yaml` to `data/raw/`. | justfile `corpus`, README | – | – | keep | Corpus build stays. |
| `ingest.py` | Fetch -> parse + scan -> chunk -> index (incremental). | justfile `ingest`, README | – | tqdm | keep | Ingest stays. |
| `process_corpus.py` | Parse, scan, chunk to `data/processed/` without indexing. | – | – | – | done (commit b386bb5) | Subset of `ingest.py`; not in justfile or README. |
| `check_setup.py` | Startup checks from the command line. | justfile `check` / `app` | – | – | keep | Runs before the UI. |
| `init_db.py` | Create the chat-history SQLite DB. | justfile `db` | – | – | keep | UI persistence. |
| `query_index.py` | Print top chunks from dense and BM25 (manual check). | – | – | – | keep | Cheap offline debugging of the local KB. |
| `smoke_llm.py` | Send "Reply with OK" to the main model. | – | – | – | keep | Minimal paid check of OpenRouter setup. |
| `ask.py` | One cited Q&A answer in the terminal. | – | – | – | done (commit b386bb5) | Q&A flow is replaced by the planner. |
| `chat_cli.py` | Terminal chat with the Q&A agent. | – | – | – | replace-later | A terminal runner for the planner graph is useful for demos and debugging. |
| `compare_strategies.py` | Top-5 IDs and latency per strategy on a few questions. | – | – | – | done (commit b386bb5) | Superseded by `eval/tune_retrieval.py`. |
| `split_gold.py` | One-time dev/test split of the gold Q&A set. | eval/run_eval, eval/tune_retrieval (messages) | – | – | replace-later | Goes with the Q&A gold set. |
| `try_tools.py` | Run every agent tool once against the real APIs. | – | – | – | replace-later | Rewrite for the new source workers (arXiv, S2, OpenAlex). |

## Effects of the completed drops

- `dp-accounting` (with its exclusive dependencies `absl-py` and `dm-tree`) and `fpdf2` were
  removed from `pyproject.toml` and `uv.lock`. `matplotlib` stays (used by `abtest/report.py`).
- The App Guide chat profile, `/help`, the export buttons and the `dp_accountant` tool are gone
  from the UI and the agent.

## Legacy Q&A path

The inherited question-answering path stays for now. It is **removed in one commit when the UI
switches to the planner graph**. Until then it is not extended and no new code is built on it
(see CLAUDE.md).

| Part | What it is |
|---|---|
| `src/mlsec_planner/agent/graph.py` | Q&A LangGraph agent (tool loop, finalize, verify) |
| `src/mlsec_planner/agent/state.py` | Session and turn models of the Q&A agent |
| `src/mlsec_planner/generation/answer.py` | Cited free-form answer generation |
| `src/mlsec_planner/rag_trace.py` | "How this answer was built" view of a Q&A turn |
| `src/mlsec_planner/tools/registry.py` | LangChain tool wrappers for the Q&A tool loop |
| `src/mlsec_planner/abtest/` (except `stats.py`) | Q&A gold set, runner, judge, metrics, report, retrieval tuning |
| `eval/` (current scripts) | `run_eval.py`, `tune_retrieval.py`, `label_claims.py` and their Q&A data (see below) |
| `scripts/chat_cli.py` | Terminal chat with the Q&A agent |
| `scripts/split_gold.py` | One-time dev/test split of the Q&A gold set |

`abtest/stats.py` (bootstrap CIs, agreement statistics) is kept for the new eval.

## Eval directory (`eval/`)

Same columns as above. "Referenced by" lists code, config, justfile and README mentions.

| File | Purpose | Referenced by | Tests | Only-here deps | Proposal | Reason |
|---|---|---|---|---|---|---|
| `run_eval.py` | Offline A/B eval: every strategy x gold question through the Q&A agent; writes `eval/results/<run>/`. | justfile `eval`, `eval-verification`; README | – | – | replace-later (legacy Q&A path) | Runs the Q&A agent; the DeepEval-based planner eval replaces it. |
| `tune_retrieval.py` | Retrieval-only tuning: strategies x parameter grid on dev questions, no generation. | README, comments in config/strategies.yaml | – (its logic, `abtest/retrieval_tuning.py`, is covered by test_retrieval_tuning) | – | replace-later (legacy Q&A path) | Tunes the hybrid RAG on Q&A gold questions; a retrieval check for the literature workers can replace it. |
| `label_claims.py` | Hand-label claims of dev answers; judge agreement and flag precision/recall. | justfile `label`, README | test_verification (`test_label_claims_script`) | – | replace-later (legacy Q&A path) | Judge validation stays relevant, but on planner output. |
| `gold_questions.yaml` | Gold Q&A questions with gold papers, key facts and dev/test split. | abtest/gold, run_eval, tune_retrieval, scripts/split_gold, README | test_abtest (path only) | – | replace-later (legacy Q&A path) | The planner eval uses Chris-owned benchmark ideas instead. |
| `gold_questions.example.yaml` | Schema example with placeholders (not gold data). | – (only tests) | test_abtest (`EXAMPLE`) | – | replace-later (legacy Q&A path) | Goes with the gold schema. |
| `target_questions.txt` | Hand-written list of target questions by topic and type (source of the gold set). | – (no code reads it) | – | – | replace-later (legacy Q&A path) | Planning note for the Q&A gold set. |
| `results/` | Past run outputs: reports, summaries, plots, LLM caches, `test_runs.log`. | README (quotes results) | – | – | keep | Evidence for the README numbers and the default-strategy choice; read-only history. |
