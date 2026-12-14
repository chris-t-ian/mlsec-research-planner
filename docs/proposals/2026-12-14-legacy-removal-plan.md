# Legacy Q&A removal: map (step 1)

Date: 2026-12-14. Author: stream D. Status: proposal, read-only analysis. Nothing was deleted or
edited. Base: main at e71cba0 (1883 tests collected, 6 deselected).

Method: AST import graph over `src/`, `app/`, `scripts/`, `eval/`, `tests/` (every `import` and
`from ... import`, also inside functions; app modules resolved by bare name because
`pyproject.toml` sets `pythonpath = ["app"]`), plus a grep for dotted module names in strings
(monkeypatch targets, `LEGACY_MODULES`). The graph script lives in the stream-D scratchpad, not
in the repo. Reachability: "removed set R" = the spec candidates; "kept" = everything else.

## 0. Findings that change the picture

1. **`get_tool_calling_llm` stays used.** `agent/planner/llm_client.py` (line 211) calls it, so
   it is not orphaned. What does become unused in `llm.py`: `get_streaming_llm`,
   `ChatStreamingLLM`, `StreamingLLM`, `StreamResult`, `_EmptyResponse`, `_StreamInterrupted`
   (only `agent/graph.py` and `generation/answer.py` use them). `get_chat_model` stays
   (`scripts/smoke_llm.py`, internal). **But** `tests/planner/test_budget_guard_nodes.py` (stream
   A) imports `StreamingLLM` and `ChatStreamingLLM` and lists `get_streaming_llm` in
   `RAW_MODEL_FACTORIES`: that guard test would break if the streaming types go. Stream A is
   editing `llm.py` right now (record/replay cache). Recommendation: do NOT touch the streaming
   part of `llm.py` in this removal; follow up after A's cache merges (open question Q3).
2. **`security/*` loses its only runtime caller.** `canary`, `injection_detect`,
   `input_validation`, `output_filter`, `tool_policy` are imported only by `agent/graph.py` (and
   `agent/state.py` for canary). The planner path wires none of them. Their unit tests
   (`test_security`, `test_output_filter`) stay green, but input validation, injection check on
   the user idea, canary and the URL/image output filter would exist only as unwired modules
   (open question Q1).
3. **`verification/*` loses all runtime callers** (`verifier` <- graph, abtest.runner;
   `claims` <- graph, verifier, app/render; `agreement` <- eval/label_claims). It stays as a
   library with tests, and `agreement.py` depends on `abtest/records.py` (-> `abtest/gold.py`),
   which are in the removal set (see section 2).
4. **Legacy tool package becomes orphaned.** `tools/{__init__,base,arxiv_tools,citations,
   semantic_scholar,arxiv_ids}.py` are reached only from `tools/registry.py`, `agent/graph.py`,
   `security/tool_policy.py`, `scripts/try_tools.py` and tests. The spec does not list them, so
   they are kept; they are dead at runtime (scenario B in section 4; open question Q4).
5. Planner path imports none of the removed modules (`tests/test_legacy_isolation.py` already
   proves it in a fresh interpreter). `app/card_*`, `gate1_*`, `progress_*`, `run_end`,
   `planner_run`, `planner_chat` do not import `render` or `main`.

## 1. Per file (owner: A = core incl. tests outside tests/app, D = app/, public/, tests/app)

### src/

| File | Action | Owner | Reason |
|---|---|---|---|
| agent/graph.py | delete | A | Q&A graph; importers: app/main, abtest.runner, eval/run_eval, agent/__init__, 4 tests (all removed or edited below) |
| agent/state.py | delete | A | SessionState, TurnResult, TraceStep...; importers: graph, rag_trace, abtest.runner, app, tests |
| agent/__init__.py | edit | A | lazy re-exports of graph/state go; leave the package docstring only (`agent.planner` is a subpackage and needs no re-export) |
| generation/answer.py | delete after move | A | importers: graph, abtest.runner, app/render, verification.verifier, tests; helpers move first (section 2) |
| generation/prompts.py | keep | - | spotlighting; used by planner/spotlight, overclaim, tools/sources/_common, local_kb, verifier |
| generation/__init__.py | keep | - | package marker |
| rag_trace.py | delete | A | only app/main, app/render and 2 tests; needs `TurnResult` |
| tools/registry.py | delete | A | only agent/graph and tools/__init__ |
| tools/__init__.py | edit | A | drop the `build_tools` export (lazy `_EXPORTS` and `TYPE_CHECKING` block) |
| tools/{base,arxiv_tools,citations,semantic_scholar,arxiv_ids}.py | keep (orphaned) | A | not in the spec list; dead at runtime after removal, tests remain (Q4) |
| abtest/gold.py, judge.py, metrics.py, records.py, report.py, retrieval_tuning.py, runner.py | delete | A | Q&A eval; `records.py` content moves first (section 2) |
| abtest/stats.py | keep | A | no abtest imports; used by verification/agreement; tests move out of test_abtest |
| abtest/__init__.py | keep | A | holds stats |
| security/* | keep | - | spec; but unwired (Q1) |
| verification/{claims,verifier,agreement}.py | keep; edit verifier and agreement | A | imports re-pointed (section 2) |
| retrieval/*, ingest/*, startup.py, auth.py, config.py, persistence/*, models.py, events.py | keep | - | planner path or app uses them |
| llm.py | keep, no edit now | A | see finding 1 |

models.py: `CitationError`, `ToolCitation`, `SecurityEvent` are referenced by no kept file
after removal (name grep). Leave for a later pass; do not touch in this change.

### app/, public/

| File | Action | Owner | Reason |
|---|---|---|---|
| app/render.py (1184 lines) | delete | D | entirely Q&A rendering: ChainlitSink, IngestTaskSink, answer/claim/RAG views; no planner module imports it (checked) |
| app/main.py | edit | D | section 6 |
| app/planner_chat.py, planner_run.py, run_end.py, card_*.py, gate1_*.py, progress_*.py | keep | D | planner UI; `PLANNER_PROFILE` constant disappears if the profile concept goes (section 6) |
| public/claims.js | delete | D | claim-badge tagging for Q&A answers |
| public/custom.css | edit | D | drop the claim-badge block (lines ~64 to 105); rest is theme |
| public/guide.svg | delete | D | referenced nowhere (the App Guide profile is gone) |
| public/{favicon.svg, logo_*.svg, theme.json} | keep | D | |
| chainlit.md | edit | D | welcome text describes the Q&A assistant (tools, /help, RAG view); needs the planner text. Wording of the threat-model sketch and bound rationales is not involved |
| .chainlit/config.toml | edit one line | orchestrator (main) | `custom_js = "/public/claims.js"` must go with the file; not in D's tree |

### scripts/, eval/, justfile, docs

| File | Action | Owner | Reason |
|---|---|---|---|
| scripts/chat_cli.py | delete | A | imports `ResearchAgent`; cleanup-proposal wished for a planner terminal runner: `scripts/run_planner_e2e.py` already is one |
| scripts/split_gold.py | delete | A | Q&A gold split |
| scripts/try_tools.py | delete | A | imports `build_tools`, `confirm_ingest` (legacy tools) |
| scripts/{query_index,check_setup,ingest,init_db,smoke_llm,build_corpus,...planner scripts} | keep | - | no removed imports |
| eval/run_eval.py, tune_retrieval.py, label_claims.py | delete | A | import abtest.runner / graph |
| eval/gold_questions.yaml, gold_questions.example.yaml, target_questions.txt | delete | A | Q&A gold data (not `benchmarks/`; Chris-owned planner benchmark is untouched) |
| eval/results/ | keep | A | read-only history, quoted by docs/legacy-README.md |
| justfile | edit | A | remove recipes `eval`, `eval-verification`, `label` and the two `default_*` variables; `app`, `test`, `lint`, `check`, `ingest`, `corpus`, `db`, `setup` stay |
| README.md | edit (2 lines) | orchestrator | intro says "reuses ... canary tokens and claim verification"; rewrite after Q1/Q2 are decided |
| docs/cleanup-proposal.md | edit | orchestrator | mark rows done with the removal commit |
| docs/legacy-README.md | keep | - | explicitly describes the old app |
| config/strategies.yaml, config/settings.yaml | list only | main | comments name `eval/tune_retrieval.py`; settings keys possibly unused after removal: `models.eval_judge`, `models.retrieval_tuning`, `agent.max_agent_steps`, `generation.*`, `verification.*` (verify by grep in step 2; `agent.default_strategy` is still read by startup) |

## 2. Helpers that kept modules import from removed ones

| Kept module | Imports | From (removed) | Move to |
|---|---|---|---|
| verification/verifier.py | `GenerationError`, `parse_citations` | generation/answer.py | new `verification/citations.py`. `parse_citations` pulls with it: `ParsedCitations`, `make_excerpt`, `_render_run`, `_parse_tool_markers`, the `_GROUP/_RUN/_TOOL_*` regexes, `GenerationError`; tests also use `make_sources`, `author_year_label`, `surname`, so those move too (all pure, depend only on `models`) |
| verification/agreement.py | `EvalRecord` | abtest/records.py (which imports `QuestionType`, `Split` from abtest/gold.py) | `verification/records.py` with `EvalRecord` and the record classes it needs; the two Literals are inlined. Alternative (smaller): `agreement.py` takes a minimal local model with the 8 fields it reads (arm, run_id, question_id, question, claim_checks, sources). Stream A picks; see Q2 |
| verification/agreement.py | `accuracy`, `cohens_kappa` | abtest/stats.py | nothing: stats stays |
| generation/prompts.py | - | - | nothing imported from a removed module |
| app (planner modules) | nothing | render / rag_trace | nothing to move; `escape_md` etc. already live in `card_markdown` / `progress_model` |
| app/render.py's `md`, `table`, `paper_link` | (used by main's `_handle_ingest` only) | - | not needed after removal |

`citation_ref_name` and `render_with_references` (answer.py, used only by app/render) are
deleted with their test.

## 3. Tests

Counts from `pytest --collect-only`. "Delete" = tests only the removed module's behaviour.
"Re-point" = protects something that stays; move or change imports.

| Test file | Tests | Delete | Re-point | Notes |
|---|---|---|---|---|
| test_agent.py | 23 | 23 (4 held) | 0 | Q&A graph behaviour. HELD until Q1 is answered or a planner-path test replaces them: `test_injection_blocked_without_model_calls`, `test_invalid_input_is_rejected_friendly`, `test_canary_leak_in_answer_is_blocked`, `test_canary_in_tool_args_blocks_tool` (the two ingest tests have no planner subject and go with the graph; module tests in test_security stay) |
| test_app_render.py | 33 | 33 | 0 | render.py (owner D although the file sits outside tests/app; must go in the same commit as render.py) |
| test_rag_trace.py | 10 | 10 | 0 | rag_trace.py |
| test_retrieval_tuning.py | 11 | 11 | 0 | abtest/retrieval_tuning.py and gold; nothing kept imports them |
| test_abtest.py | 30 | 26 | 4 | keep as `tests/test_stats.py`: `test_bootstrap_is_reproducible_with_seed`, `test_paired_bootstrap_values`, `test_bootstrap_edge_cases`, `test_accuracy_and_cohens_kappa` (stats.py stays) |
| test_generation.py | 24 | 4 | 17 + 3 conditional | delete: 3 `test_answer_*`, `test_render_with_references_*`. Move: `surname`, `author_year`, `make_sources`, `make_excerpt`, `test_parse_single_and_adjacent_markers`, `test_parse_comma_lists_and_missing_space`, `test_parse_ignores_non_citation_brackets`, `test_invalid_markers_are_removed_and_logged`, `test_parse_without_markers_has_no_citations`, `test_tool_markers_validated` (10 tests in all) to `tests/test_citations.py`; `boundary`, `system_prompt_rules`, `injected_delimiters`, `datamarking_mode` (4) to `tests/test_prompts.py` (spotlighting guarantee, kept). Re-point means: the logger name in `test_invalid_markers_are_removed_and_logged` changes from `mlsec_planner.generation.answer` to `mlsec_planner.verification.citations` (its `caplog.at_level(..., logger=...)`); every assertion stays as is, nothing loosened. 3 `test_chat_streaming_llm_*` stay in a `tests/test_llm_streaming.py` while the streaming types stay in llm.py (Q3) |
| test_verification.py | 30 | 1 | 29 (imports) | delete `test_label_claims_script` (loads eval/label_claims.py). Others: change imports of `GenerationError/make_sources/parse_citations` (-> verification.citations) and `EvalRecord` (-> verification.records); `ResultStore/RunManifest/save_manifest` are used only by the deleted script test |
| test_injection_e2e.py | 6 | 4 (all held) | 2 | per test: `test_corpus_is_retrieved_by_the_agent` re-point (sanity that poisoned chunks are retrievable; run it through `LocalKBSource`/retrieval, not the agent); `test_hidden_latex_text_is_quarantined_at_ingest` re-point (ingest + retrieval assertions; the closing "no model sees it" part holds only if the re-pointed test runs through `LocalKBSource`, the planner's retrieval path); `test_visible_injections_are_flagged_but_only_passed_as_spotlighted_data` HELD: it also checks that poisoned text never reaches the system prompt and appears only inside a `<<SRC-` block (lines 322-350), which no planner test checks today; keep its ingest-flag part as a re-point and delete the rest only after the new planner test of the gap table exists; `test_markdown_image_exfiltration_is_stripped` HELD: delete only after Q1 is answered or a planner-path test replaces it; `test_canary_leak_is_replaced_by_refusal` HELD: same; `test_tool_calls_requested_by_retrieved_text_are_blocked` HELD: delete only after the small planner test "no ingest/side-effecting tool in `worker_tools`" exists (the other planner coverage is partial, see gap table). The corpus fixture (ingest + index with the hash embedder) is kept and re-pointed to retrieval level |
| test_hardening.py | 22 | 1 (+1 cond.) | 0 | delete `test_agent_turn_survives_semantic_scholar_outage` (ResearchAgent). `test_streaming_llm_falls_back...` stays while streaming types stay (Q3). Edit the imports (ResearchAgent, AgentDeps, SessionState, AnswerDeps, `_FixedStreamingLLM` helper block) only. `test_app_exits_at_startup_with_readable_message` imports `main`: stays; main must keep `run_checks("app")` at import time |
| test_persistence.py | 7 | 1 | 6 | delete `test_session_state_canary_never_reaches_thread_metadata` (needs SessionState; the planner stores nothing in `cl.user_session`, checked by grep). Remaining 6 only lose the unused import |
| test_legacy_isolation.py | 2 | 0 | 2 (edit) | `LEGACY_MODULES` lists modules that will not exist, so test 1 becomes vacuous: replace it by a check that the removed module files no longer exist and that the planner probe imports load. Test 2 (`test_lazy_packages_keep_public_names`) keeps `tools`; the `agent` half goes with the re-exports. This is an edit of a guard test, so Chris or the reviewer confirms (Q5) |
| test_budget_guard_nodes.py | - | - | edit only if streaming types go | see Q3 |
| test_tools_arxiv.py | 23 | 4 | 19 (import) | the section "StructuredTools" (`test_build_tools_names_and_no_confirm_tool` and the 3 tests that call `_tool(...)`, lines 388 to 440) tests `tools/registry.py` and goes with it; the rest calls the tool functions directly. Drop `build_tools` from the import and delete the `_tool` helper |
| test_security.py, test_output_filter.py, test_tools_citation_graph.py, test_core_skeleton.py | - | 0 | 0 | module-level tests, unchanged |
| tests/app/* | - | 0 | 0 | no test there imports render or main; unchanged |

Totals: 118 tests deleted, of which 8 are HELD (4 in test_agent, 4 in test_injection_e2e: the
security e2e tests named above) and are deleted only after Q1 is answered or a planner-path
test replaces them; so 110 are deleted unconditionally. Up to 4 more conditional on Q3 (1 in
test_hardening, 3 streaming tests of test_generation if the types go). About 79 re-pointed
(4 + 17 + 29 + 2 + 6 + 19 + 2; 54 of them import-only, the rest moved to new files, the logger
rename is among the moved ones). Suite after: roughly 1883 - 118 = 1765, plus the new tests of Q1.

### Guarantees that lose their only end-to-end test (Chris decides, nothing silently dropped)

| Guarantee | Test today (through the Q&A graph) | Planner-path test today | Needed |
|---|---|---|---|
| Retrieved text reaches an LLM only spotlighted (injected phrase never in the system message, only inside a `<<SRC-` block) | test_injection_e2e (visible injections) | partial: test_literature, test_judge_node, test_planner_node, test_designer_node and test_critic_overclaim count delimiters on harmless fixtures; only test_critic_overclaim (`test_injection_in_design_text_stays_inside_the_block`) feeds a poisoned text | NEW planner test needed: worker or judge node fed a poisoned chunk; assert the phrase is absent from the system message and present only inside the SRC block. The e2e test stays HELD until it exists |
| Hidden LaTeX text is quarantined, never retrieved, never in a prompt | test_injection_e2e | the ingest scan has unit tests (test_injection_scan, test_index); the planner's retrieval source `LocalKBSource` has test_local_kb | re-point the 2 corpus tests to `LocalKBSource` on the poisoned corpus: "quarantined chunk is not returned" |
| Tool calls requested by retrieved text are not run | test_injection_e2e, test_agent | partly: test_literature `unknown_tool_is_reported`, `invalid_arguments_never_reach_the_source`, `worker_tools_use_search_request_schema`; the planner has no side-effecting tool at all | none beyond a one-line check that no ingest tool is in `worker_tools` (new test, small) |
| Side-effecting tools need explicit confirmation | test_agent ingest tests, test_security `confirm_ingest` | no planner tool can ingest | none (module tests stay) |
| User input validation and injection check before any LLM call | test_agent (`injection_blocked_without_model_calls`, `invalid_input_is_rejected`) | NONE: the idea goes unvalidated from Chainlit to the Planner node | new wiring plus test (Q1) |
| Canary leak in output is replaced by a refusal | test_agent, test_injection_e2e | NONE: no canary in planner prompts | decision whether the planner gets a canary (Q1) |
| External image / URL exfiltration stripped from the output | test_injection_e2e; `output_filter` unit tests stay | NONE: report/card markdown is escaped (`escape_md`) but not filtered | wire `output_filter` into the Gate 2 / report text, or accept escaping only (Q1) |

## 4. Dependencies that become unused (pyproject.toml is shared, main only; list only)

- **matplotlib**: only `abtest/report.py` imports it (checked over src, app, scripts, eval,
  tests). Removable.
- Nothing else: the third-party imports of the removed files (`langgraph`, `langchain_core`
  tools, `plotly` via `card_figure`, `chainlit`, `yaml`) are all still used by kept files.
  Scenario B (legacy `tools/` package also removed) adds no further removable dependency.
- Settings/config keys: see the `config/*.yaml` row in section 1.

## 5. tests/test_architecture.py

Stays untouched. It parses `src/` for `chainlit` imports only; it references no removed module.
`tests/test_legacy_isolation.py` is the only architecture-flavoured test that names removed
modules (section 3, Q5). Deleting `agent/state.py` etc. cannot make `test_architecture` fail.

## 6. Planner as the only and default Chainlit profile: `app/main.py`

Remove: imports of `render` (all names), `SessionState`/`TurnResult`, `confirm_pending_ingest`,
`default_agent`, `run_turn`, `build_rag_trace`, `IngestRequest`, `get_strategy`,
`strategy_names`, `StrategyConfigError`, `Select`, `Slider`, `utc_now`, `ValidationError`
(only if nothing else needs it); constants `SESSION_KEY`, `RESEARCH_PROFILE`, `INGEST_TIMEOUT_S`,
`MAX_TOP_K`, `CONFIG_ERROR`; functions `_new_session`, `_session`, `_chat_settings`,
`_apply_settings`, `on_settings_update`, `_render_turn`, `_send_rag_view`, `_handle_ingest`,
`_is_planner_profile`, `RESEARCH_STARTERS`; the Q&A branch of `on_chat_start`,
`on_chat_resume` and `on_message`.

Keep: the fail-fast `run_checks("app")` block (a test depends on it), `chat_data_layer`,
`password_auth`, `default_rate_limiter` check, `GENERIC_ERROR`, `_error_id`.

Change: `on_chat_start` sends `welcome()`; `on_message` rate-limits, then `handle_idea`.
`on_chat_resume` becomes a no-op or is removed (planner runs are not resumable; resumed threads
show their stored messages either way).

Profile decision (cannot be settled statically, so it is an open item): either (a) drop
`@cl.set_chat_profiles` completely and move description and starters to `chainlit.md`/a
`@cl.set_starters`, or (b) keep one `ChatProfile` (default) so the thread tag stays. I recommend
(a) because a single-entry profile selector is noise; it needs a 5-minute click-through by Chris
because Chainlit's rendering cannot be checked offline. Old threads in `data/` tagged
"Research Assistant" stay readable; no migration.

`PLANNER_PROFILE` in `planner_chat.py` is then unused and goes with the profile.
Size: main.py shrinks from 381 to about 100 lines. Tests: today only the startup-exit test
touches main. Add 1 to 2 tests in the existing `tests/app` style (fake `cl`) that `on_message`
rate-limits and then calls `handle_idea`, without a Chainlit context.

## 7. Order of operations and estimates (main is never half-removed)

Each step is a commit that passes `uv run just test`; the whole thing is one reviewed merge of
the stream-a and stream-d branches, steps in this order.

| Step | Stream | Content | Estimate |
|---|---|---|---|
| 0 | Chris | answers to Q1 to Q5 | - |
| 1 | A (additive) | create `verification/citations.py` and `verification/records.py`; re-point verifier, agreement, test_verification; `generation/answer.py` imports the moved helpers from there (no duplicate); move stats tests to `tests/test_stats.py`, prompts tests to `tests/test_prompts.py`, citation tests to `tests/test_citations.py`. Old modules still exist and work | 1.5 h |
| 2 | D | `app/main.py` planner-only; delete `render.py`, `tests/test_app_render.py`, `public/claims.js`, `guide.svg`; edit `custom.css`, `chainlit.md`; 1 to 2 routing tests. After this nothing in `app/` imports agent, rag_trace, generation | 2 h |
| 3 | A (after 2 is on the branch) | delete `agent/graph.py`, `agent/state.py`, `generation/answer.py`, `rag_trace.py`, `tools/registry.py`, `abtest/*` except stats, `eval/*` scripts and gold data, 3 scripts, 5 test files and the delete-listed tests; edit `agent/__init__`, `tools/__init__`, justfile, test_hardening, test_persistence, test_legacy_isolation; re-point the corpus tests of test_injection_e2e | 2.5 h |
| 4 | orchestrator (main) | `.chainlit/config.toml` custom_js line, README, cleanup-proposal, remove `matplotlib` from pyproject, prune unused settings keys | 0.5 h |
| 5 | A, later | streaming types in `llm.py` and the guard test, `tools/` orphans, `models.py` leftovers (Q3, Q4) | separate task |

Total about 6.5 h plus review. Step 1 can merge on its own; steps 2 and 3 must go together,
because step 3 deletes what the old `app/main.py` imports. Step 2 alone is also safe (core still
exists, app no longer uses it).

## 8. llm.py and the concurrent record/replay work

Stream A edits `llm.py` and `agent/planner/llm_client.py`; this plan edits neither. The legacy
path's use of `llm.py` after removal: `get_tool_calling_llm` stays used by `llm_client.py`;
`get_chat_model`, `get_structured_llm`, `ChatStructuredLLM`, `LLMCallError`, `LLMConfigError`,
`AttemptHooks`, `content_text` stay used (planner, strategies, verifier, smoke script). Unused
after removal and left alone: `get_streaming_llm`, `ChatStreamingLLM`, `StreamingLLM`,
`StreamResult`. Whatever A adds for record/replay should hook `ChatStructuredLLM` and
`ChatToolCallingLLM` only; a hook on the streaming path would be dead code.

## Open questions for Chris (Q1 to Q5)

- **Q1 Security wiring.** After removal, input validation, injection detection, canary and the
  output URL/image filter have no caller in the planner path (table in section 3). The per-session
  rate limit is not affected: it stays in `app/main.py` `on_message` before `handle_idea`. The 8
  held tests (section 3) wait for this answer. Options:
  (a) wire `validate_input` + `InjectionDetector` into `handle_idea` / the Planner node and
  `output_filter` into the report text, with 3 to 4 new tests (stream A for the node, D for
  the app); (b) keep the modules as unwired library code and say so in the README. Recommend (a)
  for input validation and the output filter before the removal merges, skip the canary (the
  planner has no secret in its prompts; confirm), otherwise the claim "security layer" in the
  README is untrue.
- **Q2 verification/.** All three modules lose every runtime caller; `agreement.py` also needs
  `EvalRecord`. Keep as spec says (move the records), or delete agreement + verifier + claims
  with their 30 tests? Recommend keep `claims` and `verifier` (the writer step may use claim
  verification), and keep `agreement` only if the DeepEval judge validation will use it;
  otherwise delete it with `eval/label_claims.py`.
- **Q3 Streaming types in llm.py.** Removing them breaks `test_budget_guard_nodes.py` (imports
  them; stream A's file). Recommend: leave them for now, ask A to drop them (and fix that test's
  imports, no assertion weakened) after the record/replay merge.
- **Q4 Orphaned legacy `tools/` package** (S2 client, arxiv_tools, citations, base, ids,
  `security/tool_policy.py` depends on it; about 960 lines, about 30 tests). Not in the spec list.
  Recommend a second removal round together with `tool_policy` once Q1 is decided, not now.
- **Q5 Editing `tests/test_legacy_isolation.py`.** Its first test has no subject after the
  removal. Recommend replacing it with the "removed files stay removed + planner probe imports
  load" check and trimming test 2 to `tools`. That is an edit of an existing guard test.

Not determinable statically (listed, not guessed): how Chainlit renders a UI with no chat
profile (section 6); whether any config key in `settings.yaml` is read only by removed code
(grep in step 3 settles it); whether `docs/legacy-README.md` links must stay valid (it is
history and keeps its references).
