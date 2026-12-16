# Stream A decision log

Decisions taken autonomously in Stream A (graph, `src/mlsec_planner/agent/`). One entry per
decision: date, question, options, choice, reason. Decisions Chris made himself are in the
session prompts, not here.

## Notes for other streams

- **Stream D (UI), 2026-12-09:** never resume Gate 1 with `Command(resume=None)`: LangGraph
  1.2.24 treats `None` as "no resume value" and fails inside `pregel/_loop.py`
  (`UnboundLocalError`) before the node runs. Send a `Gate1Decision` or its dict.

## Decisions

### D1: Judge confidence cap
- Date: 2026-12-09
- Question: The contract validator rejects "no_prior_work_found + failed source + high" but does not lower it; who lowers?
- Options: (1) node applies exactly the validator's rule; (2) catch the ValidationError and retry with "medium".
- Choice: (1) `_effective_confidence` mirrors decision 1 only, no other caps; `judgement.confidence` keeps the LLM's value.
- Reason: catching a ValidationError would hide unrelated contract violations; no new rule is introduced.

### D2: Judge on an empty JudgeContext
- Date: 2026-12-09
- Question: Call the judge LLM when no paper was retrieved?
- Options: (1) call it as usual; (2) build a "no prior work" judgement in code.
- Choice: (1).
- Reason: `NoveltyAssessment.judgement` is "as returned by the LLM"; records never fake LLM output.

### D3: Judge retry refused or failed after a first answer
- Date: 2026-12-09
- Question: The single judge retry is refused by the budget guard or fails; what is kept?
- Options: (1) keep the first answer if its references are valid, with its failed quotes; (2) drop it.
- Choice: (1), `judge_retries=0`, status from the guard (BUDGET_EXHAUSTED / FAILED) so the run ends in a partial report.
- Reason: decision 7 drops answers only for invalid references; a quote failure is recorded, not fatal.

### D4: Judge retry message
- Date: 2026-12-09
- Question: How does the retry name the problems?
- Options: (1) second single-shot call: first user message + `judge_retry.md` with the problems; (2) multi-turn with the rejected answer.
- Choice: (1); the problems (they quote the judge's output, which may echo retrieved text) are spotlighted.
- Reason: `guarded_call` is (system, user); spotlighting rule for anything derived from untrusted text.

### D5: Judge retry budget accounting
- Date: 2026-12-09
- Question: The retry's guard must count the first attempt's spend, which is not yet in state.
- Options: (1) pass a state view with the first call's LLMCalls appended; (2) add a parameter to `guarded_call`.
- Choice: (1).
- Reason: keeps the documented `guarded_call` signature; same arithmetic.

### D6: Literature phase estimate, prompt size per step
- Date: 2026-12-09
- Question: Decision 4 needs a worst-case step cost before the worker has run; later steps also carry tool results of unknown size.
- Options: (1) every step priced with the worker's first-step prompt (system + sub-question + tool schemas) plus the full output cap; (2) add a chars-per-token constant to bound future tool results.
- Choice: (1). The output-cap term is exact; growth of the input is covered by each worker's hard stop at budget/n_workers.
- Reason: (2) would introduce a new threshold (Chris-owned); at current prices the output cap dominates (8192 x $0.18/1M per main-model step).

### D7: Judge phase estimate
- Date: 2026-12-09
- Question: What exactly is "one attempt + one retry"?
- Options: (1) 2 x worst case of the first-attempt judge prompt; (2) also count the wrapper's parse retries (llm.max_retries).
- Choice: (1), using `1 + MAX_JUDGE_RETRIES`; the retry note's extra tokens are not added.
- Reason: matches decision 4 literally; wrapper-level retries stay under the per-attempt hard stop.

### D8: budget_guard wiring
- Date: 2026-12-09
- Question: How does one `budget_guard` function serve two phases and know prices?
- Options: (1) keyword `phase` bound per graph node (`budget_literature`, `budget_judge`), BudgetGuardDeps holds the worker/judge client deps read-only; (2) one node inferring the phase from state.
- Choice: (1); the guard counts tokens with the same helpers as the hard stop (`structured_prompt_tokens`, `messages_prompt_tokens`) and the same prompt builders as the nodes (`messages.py`).
- Reason: explicit graph, no duplicated prompt assembly; estimate and actual call cannot drift apart.

### D9: Worker prompt files created before Task 4
- Date: 2026-12-09
- Question: The literature estimate needs the worker's prompt, which belongs to Task 4.
- Options: (1) create `prompts/worker.md` and `worker_user.md` DRAFT stubs and `messages.worker_prompt` now; (2) estimate without the prompt.
- Choice: (1); the sub-question is not spotlighted (it is the plan approved at Gate 1, not retrieved text).
- Reason: decision 8 approved worker.md as a DRAFT stub; Task 4 reuses the same builder.

### D10: Search arguments the worker overrides
- Date: 2026-12-09
- Question: The LLM may set `topic` and `max_results` (up to 25) in SearchRequest.
- Options: (1) drop topic and cap max_results at planner.lit_top_k in code; (2) pass them through.
- Choice: (1).
- Reason: "no topic filter in retrieval yet" (Task 4) must not depend on Stream B's config default; lit_top_k is the configured per-search limit.

### D11: Worker tool surface
- Date: 2026-12-09
- Question: How are sources exposed and how do results reach the LLM?
- Options: (1) one function tool per source, `search_<source>`, SearchRequest as parameters, a one-line factual description; results as a JSON status line + spotlighted blocks; (2) one generic tool with a source argument (not in SearchRequest, would need a contract change).
- Choice: (1). Source error messages are never shown to the LLM (only kind/retryable); invalid arguments are reported as field paths + messages only.
- Reason: keeps SearchRequest as the exact argument schema; no prose labels in code; error bodies may carry untrusted response text.

### D12 (superseded by D20): ok vs failed sources
- Date: 2026-12-09
- Question: A source that failed on one search and succeeded on another: ok, failed, or both?
- Options: (1) both lists (failed = any error); (2) failed only if it never succeeded.
- Choice: (1).
- Reason: any failed search means the source was searched incompletely; decision 1 caps confidence conservatively.

### D13: Literature round number
- Date: 2026-12-09
- Question: `lit_round` is one counter, findings are tagged per pivot.
- Options: (1) round = number of rounds already merged for the current pivot (derived from findings), merge sets lit_round to that; (2) global counter reset on pivot.
- Choice: (1).
- Reason: no reset logic in Gate 1; consistent with "findings are never reset, merge filters on the current pivot".

### D14: Judge context selection
- Date: 2026-12-09
- Question: Order, caps and token budget of JudgeContext.
- Options: (1) papers without passages left out; papers ranked by best passage score (unscored last), ties by retrieval order; judge_max_papers x judge_max_passages_per_paper; no token budget; (2) also a token budget for the judge prompt.
- Choice: (1).
- Reason: a paper without text cannot be quoted, so it is not "judged"; no token-budget setting exists and adding one is a threshold (Chris-owned). The judge budget guard prices the real prompt anyway.

### D15: Worker loop limits
- Date: 2026-12-09
- Question: What happens at max_tool_calls, with parallel tool calls in one step, and on a stop?
- Options: (1) stop right after the limit without another LLM call; tool calls beyond the limit in one message are not run; budget refusal / LLM failure ends the worker with its findings; never write `status`; (2) one last LLM call to summarise.
- Choice: (1).
- Reason: the worker's output is its findings, not LLM text; LLM steps <= max_tool_calls matches the decision-4 estimate; parallel workers writing `status` would conflict in LangGraph.

### D16: Source that raises
- Date: 2026-12-09
- Question: SourceClient.search must never raise; what if it does?
- Options: (1) catch, record ToolError(kind="http", retryable=False, message=exception type only); (2) let it propagate.
- Choice: (1).
- Reason: errors never cross a node boundary; the exception text may contain upstream data.

### D17: Smoke script wiring
- Date: 2026-12-09
- Question: How does `scripts/run_planner_e2e.py` build sources, Gate 1 answers and outputs?
- Options: (1) LocalKBClient over `RetrievalDeps.from_settings` (it builds a judge client that LocalKBClient strips, so no LLM call from retrieval); `--auto-gate1 approve` = `continue` at every Gate 1, else asked on the terminal; checkpoints in `runs/e2e/<ts>.checkpoints.sqlite` next to the JSON; (2) hand-built RetrievalDeps without an LLM.
- Choice: (1).
- Reason: reuses the one factory for the index/reranker; Stream B's `_deps_for` guarantees llm=None; `runs/` is git-ignored.

### D18: Money comparisons in micro-dollars
- Date: 2026-12-09
- Question: Float sums made an exactly fitting phase look over budget ((0.01 + 0.011326) - 0.01 < 0.011326). How do budget checks compare money?
- Options: (1) one helper `llm_client.fits_budget(spent, cost, limit)`: round(usd * 1_000_000) of (spent + cost) <= that of limit, used by `_run_guarded` (guarded_call / guarded_messages_call) and `nodes.budget_guard`; (2) round each term separately; (3) an epsilon tolerance.
- Choice: (1).
- Reason: Chris's instruction (integer micro-dollars, one helper). Summing before rounding means a limit computed as spent + estimate always maps to the same integer; (2) can disagree by one at half-micro boundaries; (3) is a threshold. The worker budget split in `routing.worker_sends` is a division, not a comparison, and stays in floats.

### D19: Prompt injection point for tests
- Date: 2026-12-09
- Question: How do tests avoid the shipped prompts/ that Chris edits?
- Options: (1) `prompt_files.PromptFiles(directory)` held as `prompts` in PlannerDeps, LiteratureWorkerDeps, JudgeDeps and BudgetGuardDeps (default: shipped prompts/); messages.* take it as an argument; tests pass `planner_fakes.PROMPTS` over `tests/planner/fixtures/prompts/`; (2) an autouse fixture monkeypatching `PROMPTS_DIR`.
- Choice: (1).
- Reason: CLAUDE.md wants dependencies injected via Deps, no globals; (2) misses deps built at import time. All planner tests now use fixture prompts. Kept on the shipped files, interface only: they exist and accept the placeholders the code passes (`test_planner_prompt_files_exist`, `test_real_planner_templates_have_their_placeholders`, `test_shipped_templates_accept_what_the_code_passes`). Dropping a placeholder should fail a test; rewording never does. Module functions `load_prompt` / `render_prompt` remain as wrappers over the shipped directory.

### D20: ok and failed sources are disjoint (replaces D12)
- Date: 2026-12-09
- Question: Chris: a source with at least one failed query goes only into sources_failed (the label read "sources: local_kb; unavailable: local_kb").
- Options: (1) merge computes failed = any ToolError for the source in this pivot, ok = successful sources minus failed; workers keep recording raw per-worker `sources_ok` and `errors`; (2) also filter inside each worker.
- Choice: (1).
- Reason: the label, the confidence cap and the report read MergedLiterature only; a worker's LiteratureFindings stays a faithful record of what it saw, and the merge is the single place that decides the run-level status.

### D21: Why a node ended FAILED (no contract change)
- Date: 2026-12-09
- Question: Where does the reason for a FAILED node go, without changing contracts.py?
- Options: (1) an outcome/error field on LLMCall; (2) logger.warning in `guarded_node_call`.
- Choice: (2). LLMCall has no such field (node, model, tokens, usd, latency, from_cache) and PlannerState has no warnings key.
- Reason: Chris's instruction. The warning names node, model, the root cause's exception class (the provider error under LLMCallError / GuardedLLMCallError) and its message, whitespace-collapsed, truncated to 300 chars and passed through `redact_secrets` (sk-… keys, Bearer tokens, api_key/authorization/token=…). The e2e script configures logging at settings.logging.level (INFO), so it shows on stderr. The reason is not in the report or the checkpoint; that needs a contract field (proposed: PlannerState.warnings). Literature workers that stop on an LLM failure still log only (D15).

### D22: Source wiring in one helper, `--sources` option
- Date: 2026-12-09
- Question: Where are the four sources built, and how are they shared by the workers?
- Options: (1) `agent/planner/wiring.build_graph_deps` calls `build_infra` and `build_source_clients` once and returns `Wiring(deps, infra)` with `close()`; the e2e script uses it; (2) keep `build_deps` in the script.
- Choice: (1), with injectable factories for tests. The workers already share one `LiteratureWorkerDeps`, so the client instances are shared by construction (tests assert `is` identity and one factory call). `Wiring.close()` closes the infra and the checkpoint connection; it runs in `run_graph`'s `finally`, and `build_graph_deps` closes the infra itself if construction fails. Sources are always ordered local_kb, arxiv, semantic_scholar, openalex.
- `--sources` (default `all`, comma list, e.g. `local_kb`) was cheap (a filter over the factory's dict), so it is included; an unknown name is a setup error (exit 2). The factory is still called once and builds all four clients; unselected ones are simply not given to the workers or the tool list.

### D23: OpenRouter usage script
- Date: 2026-12-09
- Question: Where does the wrapper live and how are retries/leaks handled?
- Options: (1) wrapper `fetch_usage` inside `scripts/openrouter_usage.py` (injectable `httpx.Client` and `sleep`); (2) a new module under src/.
- Choice: (1). tenacity `wait_exponential_jitter` (1 s start, 8 s cap), 3 attempts, retries on timeout, network error, 429 and 5xx; 401/403 and other statuses fail at once. All error messages are fixed strings plus the status code, never `str(exc)` or response text, so the key cannot leak; the script logs nothing but the same friendly message. Prints usage, limit, limit_remaining (if present) and nothing else from the response (e.g. not the key label).
- Reason: a one-off script, no other caller; a src/ module would need an architecture decision. Tests monkeypatch the module's `get_settings` (the real one configures global logging, which tests must not do).

### D24: Worker bake-off script
- Date: 2026-12-09
- Question: how is only the worker model replaced, and how are schema failures, cost stop and scoring defined?
- Choices: (1) `build_graph_deps(worker_model=...)` and `tool_client(..., model=...)`: planner, judge, designer, critic keep the configured models; `main` is not overridden because the planner uses it too. (2) planner.use_fallback_model is forced off in an in-memory settings copy; settings.yaml is never written. (3) Worker schema failures = tool calls in LLM answers whose args fail `parse_request` or whose tool name is unknown, counted by a wrapper around the worker LLM installed by the script (invalid arguments are otherwise visible only in tool messages); calls beyond the tool-call limit are counted although never executed. (4) Cumulative stop: before each run, skip the rest if measured spend + budget_per_run > max_total; a run that raised is charged its full budget (its cost is unknown). (5) Items with empty expected_ids (no-prior-work labels) need only the verdict (benchmark: expected_ids iff prior work). (6) The budget pre-check compares in micro-USD (6 x 0.1 fits 0.6). (7) Failed-run errors are recorded as the exception class name only.
- Reason: smallest change that keeps the guard, prices and LLMCall attribution intact; no contract change.

### D25: Judge passages chosen by rerank relevance
- Date: 2026-12-09
- Question: how are the judge_max_passages_per_paper passages of a paper chosen, given that Passage.score is not comparable across queries and sources (dev-01: arxiv:2508.21146#34:0 mentions DCR, retrieved, not selected)?
- Options: (1) keep Passage.score; (2) injected `PassageScorer` (agent/planner/passage_scorer.py) backed by the local cross-encoder from retrieval/.
- Choice: (2), Chris's decision. Relevance = max over [idea] + sub-question texts of the reranker score on the sanitized Passage.text; top N per paper, ties in original order, output best first. Only papers with more than N passages are scored (others unchanged). Scorer failure or wrong score count -> old selection plus a logger.warning (exception class only). The scorer is optional in `JudgeContextDeps` (None = old behaviour, existing tests unchanged). `wiring.passage_scorer` builds it once per run: `retrieval.reranker` if present, else `CrossEncoderReranker.from_config(settings.retrieval)`; the model loads lazily on the first call. step_finished metadata carries `passages_reranked` and `passage_scorer`.
- Paper ranking NOT changed: it still uses max(Passage.score) per paper, the same non-comparable score. Assessment: a paper whose best passage came from a low-scale query/source can rank below a worse paper, so papers cut by judge_max_papers may be the wrong ones. Recommendation: rank papers by the max relevance of their passages (same scorer, all passages), as a separate tuning decision for Chris.
- Bake-off review lows (separate commit 83d6bec): cumulative stop compares in micro-USD; wiring closed if instrument_worker raises; summary.md notes list-price cost.

### D26: Markdown report writer
- Date: 2026-12-09
- Question: where does the Markdown live, and how is untrusted text escaped?
- Options: (1) pure `agent/planner/report_markdown.render_report_markdown(report)`; the e2e script writes `runs/e2e/<ts>.md`; writer_node still returns only the ResearchReport (neither ResearchReport nor PlannerState has a field for it); (2) a new contract field.
- Choice: (1). Escaping: backslash, backtick, `[`, `]`, `<`, `>` are backslash-escaped and whitespace/newlines flattened, so untrusted text cannot open a heading, list, fence, tag or link. The label is escaped but otherwise verbatim. The report carries paper ids only (no titles), so closest work shows `paper_id`. Quote status is MATCH unless the (passage_id, quote) is in `assessment.failed_quotes`.
- Reason: no contract change; deterministic and testable offline.

### D27: Review lows from the passage-ranking commit
- Date: 2026-12-09
- Question / choices: (1) scorer failure is now visible in build_judge_context's step_finished metadata as `passage_scorer_failed` (true only when a scorer was called and failed); (2) `wiring.passage_scorer` returns None (old selection by source score, logged at INFO) when a RetrievalDeps exists whose reranker is deliberately off, and builds a CrossEncoder only when there is no retrieval at all; (3) dead `queries_for` removed; the build_judge_context docstring now says which ordering applies.
- Reason: a deliberately disabled reranker must not be silently replaced by a model load (RAM, download on a CPU-only machine).

### D28: Markdown escaping review fixes; dev-01 judge failure diagnosis
- Date: 2026-12-09
- Markdown (commit eb06dda): code spans (`passage_id`, `paper_id`) use `_code`: delimiter one longer than any backtick run, padded with a space only when the text starts or ends with a backtick (golden output for normal ids unchanged). `escape_md` also escapes a leading block character (`# - + * > | =`, `1.`/`1)`) and breaks GFM extended autolinks (`://` -> `\://`, `www.` -> `www\.`, `@` -> `\@`).
- Diagnosis of runs/e2e/20261209-144901.json (no LLM call made): three judge LLMCalls with identical tokens (19250 in / 682 out, all with usage, 3.7-4.2 s) are ONE `guarded_node_call`, not the judge-level retry. `ChatStructuredLLM.invoke_structured` (llm.py) retries `_ParseFailure` up to `llm.max_retries`=3 and resends the byte-identical request; temperature is 0.0, so the same 682 tokens came back each time. Since every attempt returned usage, it was not an HTTP error (those record zero tokens). The judge-level retry (`_check_judgement`: `_refs_exist`, quote mismatch) cannot produce 3 calls: it runs only after a successful parse and adds at most one more guarded call; a failure there ends as 2 calls with an assessment or status FAILED after a second guarded call. `with_structured_output` validates NoveltyOut WITHOUT the validation context (`_refs_exist` returns early on no context), so the parse failure is a schema-level one: a bound (quote 20..500 chars, overlap/difference <= 600, reasoning <= 1500, closest_work <= 5, open_gaps <= 5, quotes 1..3), `_evidence_required` (verdict with no closest_work quote), extra field (StrictModel), invalid verdict value, or no tool call. The saved state cannot say which: the raw output / parsing_error is not stored anywhere, and the stderr warning (exception class `_ParseFailure`, message = schema name) was lost. Most likely: a length bound or the evidence rule, given 682 output tokens of mostly prose.
- Cost finding: LLM-level retries after a deterministic validation failure resend an identical request at temperature 0 (3 x $0.0064 here, nothing gained). Recommendation for Chris (llm.py and retry policy are not stream A): do not retry `_ParseFailure` with an identical request; either fail at once or retry once with the parsing error appended (as the judge-level retry already does), and log `parsing_error` (schema field and message, no raw text) so the cause is visible.
- Plumbing: `scripts/run_planner_e2e.py` attaches `FailureCollector` (logging handler) to the llm_client logger; the same warning text (redacted again) goes into the state JSON under `failures` and is printed under "=== Failures ===". No contract change.

### D29: A2.2 literature saturation loop
- Date: 2026-12-09
- Question: where do the thresholds live, how does the second round search for what is missing, and what does a budget stop mean?
- Choices: (1) No new config: `planner.max_lit_rounds` (1..5) and `planner.saturation_min_new_papers` (0..25) already exist in config.PlannerSettings; `merge_node` already computes `saturated` (new unique papers of the last round after dedupe on canonical/alias ids < threshold), so the router reads `MergedLiterature.saturated` and `rounds`. (2) `routing.literature_stop_reason` / `after_merge(state, *, max_rounds, budget_fits)`; `build_graph` wires a conditional edge merge -> literature_worker (via `worker_sends`) | build_judge_context. (3) Round 2+ tasks: same sub-questions; `WorkerTask.exclude_paper_ids` = plan.avoid_paper_ids + every id and alias merged for this pivot (only when findings of this pivot exist). The workers already drop excluded papers from tool results, so they only see what is missing; no prompt text or placeholder change. (4) Budget: `nodes.phase_fits` (the budget guard's own test, now shared) is asked before another round. If it does not fit, the run goes on to build_judge_context with what was found (status stays RUNNING; the judge phase has its own guard); it does NOT end in the writer. (5) One step_started/step_finished pair `literature_round` per merge with {another_round, reason in continue|saturated|max_rounds|budget|stopped} and metadata rounds / new_papers_last_round / max_rounds.
- Open for Chris (shared file, not edited): config/settings.yaml still has `saturation_min_new_papers: 2` (his decision is 3); `max_lit_rounds: 3` matches. The e2e test in test_literature.py sets 3 explicitly so it is independent of the yaml. With 2 the loop runs another round whenever the last round added 2 papers.

### D30: Parse-failure retry policy and saturation count (spec 2026-12-09)
- Date: 2026-12-09
- Question: how should llm.py retry a structured-output / tool-call parse failure (D28 showed 3 identical requests at temperature 0)?
- Choice (Chris, 2026-12-09; llm.py change approved): a `_ParseFailure` is retried exactly once, with a HumanMessage appended naming the failing field(s) and the validation message ("Your previous answer was rejected: quote: String should have at least 20 characters. Answer again ..."), then the call fails. The model's raw output and any retrieved text never enter the feedback: for a pydantic ValidationError only `loc` and `msg` (<= 3 fields, 120 chars each, 300 total, `include_input=False`); for any other parser exception only its class name (those messages embed the completion); no tool call -> "no valid tool call in the answer". HTTP/429/5xx/timeout retries are unchanged (`llm.max_retries` attempts, exponential backoff). Applies to `ChatStructuredLLM` and `ChatToolCallingLLM`; the streaming wrapper never raised parse failures.
- Visibility: `LLMCallError.parsing_error` (new optional attribute, also on `GuardedLLMCallError`) and the root-cause message `"<Schema>: <field>: <msg>"`, so the guarded_node_call warning and the e2e `failures` entry show the cause (failure_reason already reads the root cause).
- Budget: every attempt is still one hook pair (before = budget check, after = one LLMCall); a refusal before the retry sends nothing.
- Existing tests changed (policy change, not loosened): three tests that expected 3 LLMCalls after three unparseable replies now expect 2 (test_budget_guard_nodes, test_llm_client_skeleton, test_planner_node).
- Also in this range: `new_papers_last_round` = canonical papers of the merged list none of whose ids (paper_id + alt_ids, normalised) occur in an earlier round, so dedupe merges cannot give 0 or negative by subtraction; report_markdown escapes `* _ ~ &` as well.

### D31: A2.3 experiment designer node (draft prompts, flag off by default)
- Date: 2026-12-09
- Question: how does the second structured call take a template's JSON schema, which model, how is the graph gated?
- Choices: (1) `agent/planner/designer_config.config_out_model(template)`: an LLM-facing subclass of the template config that advertises `llm_json_schema()` (FIXED_FIELDS removed) and strips FIXED_FIELDS keys from input; `finalize_config` sets them from the class defaults and validates with the real class. A validation failure is therefore a parse failure and uses the llm.py policy (one retry with the field named, then FAILED); no extra retry code. (2) Model: `models.main` (the planner client), Chris's decision; no new model key. (3) `planner.design_enabled: bool = False` (PlannerConfig, settings.yaml, Chris-approved). On: judge -> budget_design -> designer -> writer for any running, non-ALREADY_DONE assessment; critic and Gate 2 stay parked. Off: graph unchanged. (4) Budget phase "design" = prose call + config call, two attempts each, worst case of the real prompts (config prompt plus the output cap for the prose); `BudgetGuardDeps.designer_llm` optional. (5) `DesignerDeps.estimate_coefficients` default None -> estimate None. (6) Prompts `designer.md` / `designer_user.md` are DRAFT stubs; the assessment, critic findings and Gate 2 feedback enter only inside spotlight blocks; the prose design is passed to the config call as a spotlighted block. (7) `test_planner_settings` EXPECTED_KEYS gained `design_enabled`; the designer skeleton xfail was removed.
- Done 2026-12-15: after_gate1 "design anyway" (see the section below).

### D32: Gate 2 and interim critic wiring (spec 2026-12-09)
- Date: 2026-12-09
- Question: the critic node does not exist; how is Gate 2 wired, and where is the "critic not implemented" warning shown (Gate2Request has no warnings field)?
- Options: (1) STOP; (2) designer -> gate2 directly with no critic state; (3) a code-only stand-in node `critic` (`nodes.critic_interim_node`, no LLM) that stores a CriticReport with zero findings, designer -> critic -> gate2.
- Choice: (3), only with `planner.design_enabled`. Flag off: graph unchanged. Wiring: judge -> budget_design -> designer -> (running and a design) critic -> gate2 -> after_gate2: revise -> budget_design -> designer (the budget guard checks each revision), else writer. Designer stop or failure -> writer, never Gate 2. Warning: `nodes.CRITIC_PENDING_WARNING` = "critic not implemented" is added to the Gate 2 `step_started` payload (key `warnings`) and to `ResearchReport.warnings` while `nodes.CRITIC_IMPLEMENTED` is False (no contract field carries it into the interrupt payload itself). A2.4 replaces the stand-in with the real critic node (inserted at the same place with after_critic), sets the flag True and deletes the stand-in.
- Gate 2 rules: revisions_left = MAX_REVISIONS - revisions; revise increments `revisions` (never above MAX_REVISIONS); revise with 0 left, an invalid value or None re-interrupts with `error` (field names and messages only, "Invalid Gate 2 decision: ..." / NO_REVISIONS_LEFT). `after_critic` reads `critic.needs_redesign` and revisions left; it cannot increment `revisions`, so the real critic node (A2.4) must do that when it routes back (documented in the docstring; not wired now).

### D33: Gate error hygiene and stops on a revision round (spec 2026-12-09)
- Date: 2026-12-09
- Question: what may a Gate 1/2 error message name, and what does the report hold when a revision round stops?
- Choice: (1) `_validation_message` names only the top-level field of the gate's own decision model; any other key (unknown, possibly a secret) becomes "unknown field". Nested path parts are dropped. Both gates' tests put a secret in a key and in a value. (2) Revision round (revisions >= 1) with a budget stop at budget_design -> status BUDGET_EXHAUSTED; designer failure -> FAILED. Both route to the writer (never Gate 2), the report has that status and its warning, and keeps the last design (revision n-1) and its critic report, because a stop returns no `design` update. No behaviour change needed; tests added. (3) Gate 2 re-interrupt is built with the Gate2Request constructor (validated), like Gate 1.

### D34: A2.4 critic, deterministic checks and real node (spec 2026-12-10)
- Date: 2026-12-10
- Scope: Q1 to Q3, B1 to B3, S1, N1 to N5, C1 to C3, T1, T2, O1, O2 of docs/critic-checks.md v1.0, exactly as written; O3 (LLM) is NOT implemented (no prompt, no stub). Thresholds are module constants in critic_checks.py with the row id; no settings keys. Findings carry the row id first ("B1: ..."), no submitted free text, <= 800 chars. O1/O2 use CheckName.OVERCLAIMING with origin "deterministic". `DETERMINISTIC_CHECKS` keeps its six keys (existing test: all CheckNames except OVERCLAIMING); the deterministic overclaiming checks are `check_overclaiming`, called by the node directly.
- Node: `critic_node(state, deps, coefficients)` runs all checks, stores CriticReport(revision = state revisions, findings), no llm_calls. Blocker with target design and revisions < MAX_REVISIONS -> it increments `revisions`. `CriticDeps.llm` stays (unused until O3). `check_budget(design, cpu_hours_limit_local)` replaces the unused budget parameter; the builder passes `deps.designer.estimate_coefficients.cpu_hours_limit_local` (None -> only C1 can fire, never C2).
- Routing question: after_critic read `revisions` from the state AFTER the node incremented it, so a node-side increment and "revisions_left > 0" disagree at the last revision. Options: (a) route on state revisions (last allowed redesign lost), (b) count from the report's own revision. Choice (b): `critic.revision < MAX_REVISIONS`, the same test the node used. test_after_critic now builds the report with revision = revisions (same cases, same expectations). Builder: critic -> budget_design (budget guard before every redesign, as for Gate 2 revisions) | gate2. Revisions are one shared counter with Gate 2 "revise", so automatic redesigns use up the human's revisions (contract: max 2).
- Q rows: Q1 per failing quote (passage absent from the context counts as failing); Q3 per closest_work entry with no valid quote left (judge's failed_quotes plus the re-check); Q2 when `assessment.verified` is False or a verdict that needs evidence has no valid quote left by the re-check. Q checks are skipped without a JudgeContext in state.
- O1 fields: `ExperimentDesign.design.rationale` and `.expected_outcome` (refs "design.rationale", "design.expected_outcome"); phrases "novel", "first to", "never been", case-insensitive, whole words (`\b`). "novelty" does NOT fire "novel" (also "innovative", "first, then"): the row names the phrase, and a blocker on every "novelty" would loop the designer on harmless prose; "novelty" claims are for O3. "novel" as adjective ("a novel attack", "non-novel") fires. O2 fields: `design.expected_outcome` and `design.falsified_if`, `tpr_at_fpr_0` case-insensitive, not part of a longer name or "tpr_at_fpr_0.1".
- N5: `SAE_D_SAE = {"gpt2-small-res-jb": 24576}`, nothing else. Unknown release: warning "N5: d_sae unknown for <release>, feature ids not checked" (interim, pending Chris; the one-line change is the `severity` in check_sample_size). The release is an LLM field, so it is echoed only if it matches `[A-Za-z0-9._-]{1,60}`, else "the given release".
- Finding for Chris: N1 is unreachable for a validated config. The schema already rejects tpr_at_fpr_1e-2 with n_target_nonmembers < 1000 (MIN_EVENTS_AT_FPR / 0.01) and allows at most 1000, so the row can never fire. Implemented as written and tested with model_construct. Either the row's threshold should be above 1000 (needs a schema bound change) or the row is redundant.
- Flags: `CRITIC_IMPLEMENTED` and the stand-in `critic_interim_node` are deleted. `nodes.OVERCLAIM_LLM_IMPLEMENTED = False` with `OVERCLAIM_LLM_PENDING_WARNING` = "overclaiming LLM check not implemented", shown in the Gate 2 step_started payload (`warnings`) and ResearchReport.warnings while the flag is False.
- Tests: the six skeleton xfail cases (critic_node, check_*) removed (implemented); test_gate2_graph updated for the C1-only report, the new warning and the after_critic report revision. New: test_critic_checks.py (per row, both sides of each boundary), test_critic_graph.py (revise then Gate 2, stop at MAX_REVISIONS, C2 via coefficients, assessment blocker never routes, flag off).

### D35: Drop N1, review nits from fcf5e98 (spec 2026-12-10)
- Date: 2026-12-10
- Chris dropped row N1. Removed: the check, `TPR_1E2_MIN_NONMEMBERS`, and the tests `test_n1_boundary` and `test_n1_needs_the_metric`. docs/critic-checks.md still lists N1 (Chris updates the table); the D34 finding about N1 is moot. The shared revision counter stays.
- Nits: N5 boundary test is parametrized (24575, False), (24576, True) with no override; O1 phrases match `\s+` between words ("first\nto", double spaces); the flag-off test compares the full node and edge sets of the flag-off graph (explicit constants) instead of only the absence of four nodes.

### D36: O3 in the critic node, failure and budget policy (spec 2026-12-10)
- Note: the marker-finding carrier is superseded by contracts 1.0.3 (see D40).
- Date: 2026-12-10
- Code: `agent/planner/overclaim.py` (prompt assembly, findings, the guarded call); `critic_node` calls it after the deterministic checks. Prompts `critic_overclaim.md` / `critic_overclaim_user.md` through `CriticDeps.prompts` (new field, default shipped prompts; tests inject fixtures). `OVERCLAIM_LLM_IMPLEMENTED` and its pending warning are deleted.
- Inputs: idea (plain, like the other prompts), assessment (verdict label, open_gaps, overlap and difference per closest paper; no quotes), design (rationale, expected_outcome, falsified_if, threats_to_validity) and config (all fields of the validated config as `key: value`, which holds model, data, sizes, seeds, metrics; "none" without a config) each inside a spotlight block.
- Findings: CriticFinding(OVERCLAIMING, origin "llm", warning, target "design", ref = claim cut to 120 chars at a word boundary with "…", message "O3: <problem> Suggested: <rewrite>" on one line, cut to 800 with "…"). Warnings never block or route; `revisions` are untouched.
- Budget question: new graph phase or inside the node? Options: (1) new `budget_critic` node and a "critic" phase in budget_guard; (2) check inside critic_node. Choice (2): a skipped O3 is not a run stop, which is what a guard node's BUDGET_EXHAUSTED status means, and the flag-off and flag-on graph shapes stay unchanged. The check: 2 attempts (`MAX_ATTEMPTS`, llm.py's one parse retry) times worst_case_cost of the real prompt (incl. the OverclaimOut schema) must fit `budget_usd - spent_usd`, else O3 is skipped without a request. The guarded call (node name "critic") still refuses any single attempt that would overshoot; that refusal is also a skip. Its LLMCalls go into state "llm_calls", so Gate 2 and the report cost include them.
- Failure: a parse failure after the retry, an HTTP error (after llm.py's retries) or a refusal do not set a status. Question: PlannerState has no warnings key and the contract may not change. Choice: the node adds a marker CriticFinding (OVERCLAIMING, origin "llm", warning, target "design", ref None) with the message "overclaiming check failed" or "overclaiming check skipped (budget)"; `overclaim.critic_warnings(report)` reads these back for the Gate 2 step_started payload (`warnings`, always present, possibly empty) and for ResearchReport.warnings. They also show in the findings list at Gate 2.
- Model: the spec says `models.critic`. Neither settings.yaml nor llm.py `Role` has a critic entry on main, so `wiring.build_graph_deps` gives the critic the judge client (gemini, a different family from the main/worker model, as the contract docstring asks). Open for Chris/main: add `models.critic` (and "critic" to `Role`), then the wiring line is `structured_client(settings, "critic")`.
- Revision rounds: O3 runs on every critic pass, including those that route back to the designer on a deterministic blocker (it is a small call and the guard covers it).
- Tests: tests/planner/test_critic_overclaim.py (items, drop, empty, parse and HTTP failure, Gate 2 payload and report, budget skip and its 2-attempt boundary, spotlighting incl. fake delimiters, prose-only config "none", no routing). Replaced `test_critic_node_makes_no_llm_call` (asserted the behaviour this item removes) and the two tests of the pending warning (`test_interrupt_carries_request_and_overclaim_warning`, `test_approve_completes_with_warning`, renamed, now expect no warning when O3 ran).

### D37: Verbatim guard for O3 claims (FLAG FOR CHRIS)
- Date: 2026-12-10
- The prompt demands that `claim` is one verbatim span of the design text, 20 to 300 characters. The code enforces it: an item is dropped unless its stripped claim has 20 to 300 characters and is found (`quote_matches`, the same normalisation as the quote check) inside ONE of rationale, expected_outcome, falsified_if or a single threat (a span cannot straddle two fields), also against the sanitized form of the text the model saw. The drop count is logged at INFO with counts only, no claim or problem text.
- Consequence: a paraphrased claim is silently discarded, never shown. If the real model often paraphrases, O3 shows nothing; the log line is the only trace. Chris may want to review the 20/300 limits (copied from the prompt) and whether a drop should surface as a warning.

- D36 review fixes (same day): the markdown report lists the O3 marker only under "## Warnings" (`overclaim.is_marker`); a prompt-build or token-count error in O3 becomes the "overclaiming check failed" marker, so critic_node never raises from O3; the verbatim guard (D37) also drops a claim that is empty after `normalize_for_quote_match` (only hyphens, $ or soft hyphens). Shipped-template test added. The marker carrier is unchanged (flagged to Chris).

### D38: Semantic Scholar out of the e2e and bake-off defaults (Chris, 2026-12-10)
- Date: 2026-12-10
- `--sources` defaults to `local_kb,arxiv,openalex` in scripts/run_planner_e2e.py and scripts/run_bakeoff.py; `semantic_scholar` stays selectable by name and `all` still means all four. Both scripts got `DEFAULT_SOURCES`, `parse_sources` and `build_parser` (so the default is testable); help text and docstrings updated. Production wiring (`build_graph_deps`) is unchanged.

### D39: Prompt validation at graph build, O3 claim length (Chris, 2026-12-10)
- Date: 2026-12-10
- Startup: `prompt_check.validate_prompts()` (called first in `build_graph_deps`, before any client) loads the 5 system prompts and renders the 7 user templates with dummy values; `PROMPT_PLACEHOLDERS` is the code's side of the contract. A missing file, an unknown placeholder or a missing placeholder raises `config.ConfigError` ("Prompt file <name>.md ..."), naming the file only, never contents. System prompts are only loaded (braces in them are free text).
- Question: validate designer prompts when `design_enabled` is off? Options: only when on / always. Choice: always, as Chris said "all prompts"; the shipped files always exist, so no flag-off configuration can break on it.
- Test: tests/planner/test_prompt_check.py renders every shipped template (PromptFiles() defaults), loads every system prompt, and checks the error cases on fixture files. It asserts no wording.
- O3: the claim minimum is 20 characters AFTER `normalize_for_quote_match` (replaces the "non-empty after normalisation" rule). The upper bound 300 stays on the raw stripped claim: Chris's rule names only the minimum, and the bound limits what the model may return, not what is matched.
- Runtime catch removed from overclaim.py: a prompt error now raises. Tokenizer failure is not a prompt error and keeps the "overclaiming check failed" marker. Test `test_prompt_build_error_is_a_failed_marker_not_a_raise` became `test_prompt_build_error_raises_not_a_marker`. Marker carrier unchanged.

### D40: O3 on CriticReport.overclaim_status (contracts 1.0.3, 2026-12-10)
- Date: 2026-12-10
- The marker finding and `overclaim.is_marker`/`marker_for` are deleted. `critic_node` sets `CriticReport.overclaim_status`: "ok" (O3 ran, findings possibly empty), "failed" (parse or HTTP failure after the retry, tokenizer failure), "skipped_budget", "disabled" (no assessment, so O3 not run). `OverclaimResult.status` maps the internal outcome.
- `overclaim.critic_warnings(report)` derives the warnings from the status: "failed" gives "overclaiming check failed", "skipped_budget" gives "overclaiming check skipped (budget)". Used for the Gate 2 step_started `warnings` and ResearchReport.warnings.
- Question: where does the status show in the Markdown report? Options: Warnings section only / a critic status line / both. Choice: Warnings section only (via report.warnings), once. Reason: it is a run-quality caveat, not a finding; a second line would duplicate it and the Critic findings list stays findings only.
- Revision loop: each critic pass builds a new CriticReport with its own status.
- Tests changed because the contract removes the marker: `test_budget_too_low_skips_with_warning_and_no_request` (asserts status "skipped_budget", no marker finding), `test_o3_marker_is_a_warning_only_not_a_critic_finding` renamed `test_o3_status_is_a_warning_only_not_a_critic_finding`. New status tests for all four values (incl. "ok" with zero findings) and per-pass status.
- D39 review fix: `test_every_shipped_prompt_file_is_validated` (file stems of PROMPTS_DIR equal SYSTEM_PROMPTS plus PROMPT_PLACEHOLDERS keys; names only).

### D41: models.critic role, provider check, sources pass-through (Chris, 2026-12-10)
- Date: 2026-12-10
- Chris: new role `models.critic` (same ID as judge for now); startup check that the critic provider differs from main/worker. Supersedes the "O3 on the judge model" part of D36.
- config.py: `ModelsConfig.critic` is required and part of `configured_ids()`, so the existing missing-price check covers it (tests: unpriced critic, missing critic). `llm.Role` gains "critic"; `build_graph_deps` builds `structured_client(settings, "critic")` for `CriticDeps`. The budget guard has no critic phase (O3 checks its own budget), so it is unchanged.
- Question: where does the provider check live? Options: ModelsConfig validator / build_graph_deps. Choice: `wiring.check_critic_provider`, called right after `validate_prompts()`, before any client. Reason: the worker model can be a bake-off override that settings do not know. It compares the text before the first "/" of models.critic with models.main and with `worker_model or models.main`; a match raises `ConfigError` naming the setting. The judge and fallback are not compared (Chris named main/worker).
- Sources: `clients_factory` now takes `(infra, retrieval, sources)`; the real `build_source_clients` raises `SourceDisabledError` for a named disabled source, so `build_graph_deps` fails (infra closed) instead of returning a smaller worker list. `select_sources` raises a ConfigError if a requested source has no client (guard for other factories). Test fakes changed signature only (the third argument).
- Scripts: help text says "all" means all enabled sources. `record_source_fixtures.py`: without `--sources` it records every enabled source and prints one `[skip]` line per disabled one; naming a disabled source exits 2 with the SourceDisabledError message.
- O3 tests: the guarded-call BUDGET_EXHAUSTED path asserts "skipped_budget" and an untouched run status (monkeypatched `guarded_node_call`); the tokenizer-failure test asserts `overclaim_status == "failed"` directly.

### D42: planner.judge_paper_ranking "score" | "rerank" (Chris, 2026-12-10; follow-up of D25)
- Setting: `PlannerConfig.judge_paper_ranking`, default "score" (settings.yaml `score`). "score" is byte-identical to before (tests compare with and without scorer).
- "rerank": papers are ordered by the max PassageScorer relevance over ALL their passages (queries: idea + sub-questions, as D25), ties keep the "score"-mode order (best source score, then retrieval position), then cut to judge_max_papers. Choice (question: score every passage, or only the top papers?): every passage of every paper with a passage, in ONE scorer call, because the ranking needs all of them. The same scores choose the passages of papers with more than the cap (D25 rule unchanged: papers within the cap keep source-score order), so nothing is scored twice.
- Failure / no scorer in "rerank": falls back to "score" ordering, logs one warning and sets step_finished `paper_ranking` to "score (fallback)" ("rerank" / "score" otherwise); a failed scorer is not called a second time (`passage_scorer_failed` in step_finished). Cost: scoring all passages instead of those of the papers kept; local cross-encoder only, no LLM.
- Tests: tests/planner/test_judge_paper_ranking.py; tests/test_planner_settings.py EXPECTED_KEYS gains the key.

### D43: D41 review lows (2026-12-10)
- `wiring.provider` lower-cases the prefix (an ID with no "/" is its own provider); tests for case and no-slash.
- `run_bakeoff.run_bakeoff`: a worker candidate whose provider equals the provider of models.critic is skipped before any wiring or paid call: one printed/logged line, and per-idea records with outcome "skipped" and error "skipped: same provider as critic" (not counted as runs in the summary). Choice (one record per idea vs one per model): per idea, so the record list keeps its (model x idea) shape.
- `record_source_fixtures.record`: `out.mkdir` only after the source check; new test for `main()` exit code 2, friendly stderr, no --out directory (tests/sources/test_record_fixtures.py).

### D44: replay_judge_context.py (D42 follow-up)
- `scripts/replay_judge_context.py` rebuilds the judge context from stored run JSON in both modes with the real local cross-encoder (`wiring.passage_scorer`), guarded by `block_network()` (API key dropped, HF offline, socket connects raise). Rank = position among all papers with a passage (the real cut is judge_max_papers); a memoizing wrapper makes the full ranking reuse the scores of the timed top-N build, so the reported scorer time is one real pass. Idea id comes from matching the run's idea text to dev.yaml (runs store no idea id). Model is warmed up before timing.
- Cost finding: on the 2017 Intel CPU the rerank mode scores every passage against idea + sub-questions; a full replay of all 10 runs did not finish within 1 h, so `--only FILE...` selects runs and progress goes to stderr.
- Replay script review fixes: HF_HUB_OFFLINE and TRANSFORMERS_OFFLINE are set at the top of the script before other imports (and by `block_network`); Settings are loaded with `_env_file=None` (the replay never reads .env); main() tests cover --only, --runs-dir, skip reasons, Markdown to stdout/--out and progress on stderr.

### D45: critic_node raises without an assessment (Chris, 2026-12-10; amends D40)
- Date: 2026-12-10
- Chris: "disabled" does not cover a missing assessment. `critic_node` raises `RuntimeError("critic_node needs an assessment")` before any check runs (same pattern as designer_node / missing design); the "disabled without an assessment" branch and docstring text are gone. `overclaim_status` is now always set by O3 ("ok", "failed", "skipped_budget"); "disabled" stays in the contract Literal and default but critic_node never sets it.
- Route analysis (main 6a5713f): no real path runs the critic without an assessment. The critic is reached only from the designer (`_after_designer`, builder.py); designer_node raises without plan and assessment. Edges into the designer: budget_design, judge (`_after_judge_design` requires current_assessment), critic (`_after_critic`) and gate2 (`_after_gate2`). None of designer, critic, budget_design, gate2 writes `plans` or `assessment` (only planner/gate1 write plans, only judge writes assessment), so `assessment_for(current_plan)` stays non-None on every route to the critic.
- D40 amended: the status list there ("disabled" when no assessment) no longer applies.
- Test changed: `test_status_disabled_without_assessment` became `test_critic_without_assessment_raises_before_any_check` (raises, no LLM request). No other test built a critic state without an assessment.
- Also: `build_judge_context` docstring said rerank ties go by retrieval order; it now says score-mode order (best source score, then retrieval position), as D42.

### D46: bake-off prep: repeats, model params, retrieval metric, dry-run (Chris, 2026-12-10)
- Date: 2026-12-10
- `--repeats N` (default 1): runs per (model, idea); the cap check stays before every run (micro-USD) and `check_budget` multiplies by repeats. Run ids and per-run JSON now always carry the 1-based repeat (`<model>__<idea>__r<n>.json`, run id `...-<idea>-r<n>-<stamp>`). Two existing assertions on those names were updated (not loosened); replay_judge_context reads files by explicit path, so it is unaffected.
- `--model-param <model_id>:<key>=<value>` (repeatable). Only `reasoning_effort` (low|medium|high). llm.py has no hook and is Chris-owned, so the script sets `extra_body["reasoning"] = {"effort": v}` on the worker's ChatOpenAI after the wiring is built (before the schema counter wraps it), in memory only. Unknown key, bad value, bad syntax or a model outside --models: BakeoffSetupError before any run. Test on a fake httpx transport checks the request body.
- Question: schema validity denominator ("worker calls")? Options: worker LLM calls / tool calls. Choice: tool calls (the counter counts failures per tool call, so a per-LLM-call rate could exceed 100%). Shown as `failures/tool_calls = rate`.
- Expected paper retrieved = any expected id (normalize_paper_id, also over alt_ids) in `state["literature"].papers`, not the judge context; items without expected_ids are excluded, n shown. `expected_found` (judge citation) stays in the record and in summary.json.
- summary.md columns: schema failures/tool calls, tool errors (total, min-max), expected retrieved (literature), mean/max/total cost, verdict accuracy, judge-citation score.
- `--dry-run`: `make_plan` runs all checks (models and prices, params, budget incl. repeats, sources enabled, critic-provider clash) and prints runs and worst case; no client, graph or network, no directory created. Question: critic-provider clash in dry-run, error or note? Choice: note ("skipped"), excluded from the run count, as the real run skips it (D43). Missing prices: all listed at once in a "missing price" message, exit 2 (tested with fake settings).

### D47: bake-off run order and block-wise cap (Chris, 2026-12-10; amends D46)
- Date: 2026-12-10
- Order: repeat-major rounds; within a round idea by idea with the active models innermost. Clash-skipped models are excluded from blocks and from the block cost.
- Cap: checked before each (repeat, idea) block, measured spend + n_active x budget_per_run <= max_total in micro-USD; on failure the whole bake-off stops, so every model has the same completed (idea, repeat) set (asserted in code after the summary is written). No per-run check inside a block; a raised run is charged its full budget. Unrun blocks are recorded as skipped ("max-total reached").
- Up-front worst-case check: `check_budget` now returns a warning text (printed in dry-run and to stderr before a real run) instead of raising; parameter errors still raise.
- summary.md/json: complete rounds, blocks run (of planned, and in the last partial round), stop reason ("cap" or "done"), equal-sets flag. Dry-run prints order, block count, per-block worst case, blocks that fit at worst case.
- Tests changed because the rule changed: `test_loop_records_every_run_and_writes_summaries` (factory order), `test_budget_precheck_refuses` (renamed `..._warns_instead_of_refusing`), `test_budget_precheck_counts_repeats` (warning, not raise), `test_repeats_run_every_idea_n_times_with_indexed_names` (record order). Cap-stop tests for one model gave the same outcomes and are unchanged.

### D48: scripts/replay_judge.py (Chris spec 2026-12-11, part 1)
- Date: 2026-12-11
- Judge-only replay on stored checkpoints: `--context` (repeatable, opened with sqlite `mode=ro`, SqliteSaver with `_make_serde`, `is_setup = True` so `setup()` never runs), `--config JUDGE_MD:MODEL_ID` (repeatable), `--max-total`, `--out`, `--dry-run`. Real `judge_node`, JudgeDeps over `structured_client` for the model (fallback model off, judge model replaced in an in-memory Settings copy). Config-major, contexts innermost; cap check before every call (micro-USD, spent + `phase_estimate_usd(..., "judge")`), the first call that does not fit stops the replay and names the reason.
- Question: split of `PATH:MODEL_ID` if the model id contains ":"? Options: first/last ":". Choice: regex `^(.+\.md):(.+)$` (path must end in .md). Reason: both parts may contain ":".
- Question: failed-quote reason, the assessment keeps only the QuoteOut. Choice: recomputed against the judge context ("passage not in the judge context" / "quote not found verbatim in the passage"). Reason: length rules are moving into the quote check (pending follow-up), nothing here depends on the old 20/500 bounds.
- Question: cost of a call that raised (unknown)? Choice: charged its worst-case estimate, row status "error" with the exception class. `judge_node` itself never raises across guarded calls, so this is a safety net. Failed judge (no assessment): row status/error = the RunStatus value.
- "Uncovered dimension:" sentence = from a sentence start (string/line start or after `.!?` + whitespace) to the next `.!?` followed by whitespace or the line end; "(missing)" otherwise. Abbreviations like "e.g. " would cut a sentence early.
- Idea matching copies `match_item` (3 lines) instead of importing replay_judge_context.py (that module sets HF offline env vars at import). Acceptable verdict "n/a" when the idea is not in dev.yaml.
- Dry-run sets a placeholder API key in memory so the clients can be built (no call is possible); it prints worst case per (config, context) and in total, and does not write. Tests use fixture prompts via the `base_prompts` parameter; the script's default is the shipped prompts/ (copied to a temp dir, judge.md replaced, `validate_prompts` run on the copy).
- Finding: in runs/bakeoff/20261210-163330 all 20 gpt-5.4-nano and glm-5.2 checkpoints have no judge_context (budget_exhausted before literature merge); the deepseek ones and all of 20261211-110705 have one. Such contexts are reported as skipped.

### D49: bake-off judge failures (Chris spec 2026-12-11, part 2)
- Date: 2026-12-11
- `RunRecord.judge_failed`: per_node has "judge", no assessment and final status FAILED (so a budget stop in the judge is not a judge failure). Records without the field get it derived on load (status "failed", verdict null, "judge" in per_node) by a `model_validator`.
- summary: new column "judge failures"; verdict accuracy and judge-citation score use n = runs minus judge failures (n shown); schema validity, tool errors, expected retrieved and cost still count all runs. summary.json rows gain `judge_failures` and `judged_n`.
- `--summarize-only DIR` rebuilds summary.md/summary.json in DIR from `*__*__r*.json` records, no settings load and no call; `--models/--budget-per-run/--max-total` are no longer argparse-required but still required (parser.error) for a real run or dry-run. Spent, cap and block stats are taken from the existing summary.json if present (else spent = sum of run costs, cap = spent).
- Question: should a worker-model run with a failed judge still count in "runs"? Choice: yes (runs shown unchanged), only the two judge-based denominators drop it.

## 2026-12-11: quote length rules (20/500) move into the shared quote check
- Question: contract QuoteOut.quote is now 1..1000; where do the 20/500 rules live, and how are reasons surfaced without a contract change?
- Options: (a) in each caller; (b) one shared function in a new module, used by judge, critic, replay.
- Choice: (b) `agent/planner/quote_check.py` (`QUOTE_MIN_CHARS`/`QUOTE_MAX_CHARS`, `quote_failure_reason`: length first, then verbatim). Judge: length violation is a retry problem line (quote truncated to 80 chars + "...") and goes to failed_quotes; reasons also in the judge step event meta (`failed_quote_reasons`). Critic re-check passes `QUOTE_MATCHER` through, so the existing monkeypatch seam stays; Q1 text now names the reason. `scripts/replay_judge.py` uses the same function; its not-verbatim wording ("quote not found verbatim in the passage") is kept because an existing test asserts it, length reasons print as "quote shorter than 20 characters" / "quote longer than 500 characters".
- Reason: one definition, no contract change, no existing test touched.

## 2026-12-11: dimension conflict, replay repeats (Chris spec 2026-12-11)
- Item 0: `test_model_override_affects_only_workers` now asserts `d.critic.llm.model == SETTINGS.models.critic` (correction, every other assertion kept).
- Question: conflict check id and CheckName, since contracts.CheckName has no member for it? Options: new enum member (contract change, not allowed); reuse QUOTE_MATCH with a new id. Choice: `critic_checks.check_dimension_conflict`, id "J1" in the message, CheckName.QUOTE_MATCH, warning, target assessment. Reason: no contract change; the check guards the evidence behind the verdict. docs/critic-checks.md needs a row J1 (Chris); a dedicated CheckName member would be cleaner.
- Judge: `_check_judgement` appends `NoveltyOut.dimension_conflict()` to the retry problems after the quote problems; same single retry. Surviving conflict: verdict kept, step event meta `dimension_conflict` (text or None). No new state: critic and e2e JSON (`dimension_conflict` key in state_output) recompute from `assessment.judgement`.
- Question: should the critic raise J1 when the conflict was resolved by the retry? Choice: no, only the final judgement is checked.
- Replay: `Row.dimension` (contract field), `Row.conflict`, `Row.repeat`; the old `Row.uncovered` (reasoning sentence) is kept and still filled because existing test `test_uncovered_dimension_in_row` asserts it; the report cell shows the field, else the sentence (`shown_dimension`). Pre-1.0.5 checkpoints: langgraph rebuilds the assessment with model_construct and the judgement as a dict; loading works (checked on runs/bakeoff/20261211-110705, and a test), `dimension_of` / `conflict_of` tolerate dicts. Replay never reads stored assessments (replay_state drops them).
- `--repeats N`: order config, repeat, context; cap check before every call; dry-run worst case x N; per-config line adds "conflicts after retry k/n" over all repeats.
- run_bakeoff.py does not read the dimension today (the spec assumed it did); left unchanged.
- Item 4 (retry carries the rejected answer) NOT done: ChatStructuredLLM.invoke_structured(schema, system, user) in llm.py (frozen) has no prior-turn argument, so the guarded path cannot send assistant + user turns. Needs a stream-wide llm.py change first (see report).

## 2026-12-11: retry history (Chris spec 2026-12-11-stream-a-retry-history), part 1 of 2
- Done: `history` keyword (default `()`) in llm.py `StructuredLLM` / `ChatStructuredLLM` (messages = system, user, *history, then parse-retry feedback) and in `HookableStructuredLLM`; `guarded_call` / `guarded_node_call` / `structured_prompt_tokens` take `history` and count its tokens in every per-attempt budget check. Tests for message order, default unchanged, budget with history. Follow-ups (a) quote + conflict in one retry and (b) replay dry-run `repeats` multiplication added as tests (the code for (b) already existed).
- Question: `guarded_call` passes `history=` to `invoke_structured` only when non-empty. Options: always pass / only when given. Choice: only when given. Reason: existing fakes (tests/, other callers) implement `invoke_structured(schema, system, user, hooks=...)` and would break; spec asks for byte-identical existing callers.
- NOT done (stopped, existing tests conflict; rule: never loosen a test): judge retry as system | user | AIMessage(rejected JSON) | HumanMessage(judge_retry), `judge_retry_message` without the user prefix, retry growth in `phase_estimate_usd("judge")`. Conflicting tests: `test_judge_node.py::test_retry_succeeds_after_quote_mismatch` and `test_conflict_triggers_the_single_retry_with_a_problem_line` (read the problems from `requests[1][1]`, which stays the original user message; spotlight count 3), `test_budget_guard_phases.py::test_judge_estimate_is_attempt_plus_retry_on_real_context` (`== 2 * one`), `test_prompts_and_factories.py` (`judge_retry_message(shipped, user, [...])` three-argument signature). Needs Chris: permission to update those four tests to the new shape.

## 2026-12-11: retry history, part 2 (judge retry carries the rejected answer; Chris approved the test updates)
- Judge retry request is now system | user (byte-identical to the first) | AIMessage(rejected NoveltyOut `model_dump_json()`) | HumanMessage(judge_retry.md with the spotlighted problems). `judge_retry_message(prompts, problems)` renders only the retry turn.
- `phase_estimate_usd("judge")` = worst_case(first) + worst_case(first tokens + max_tokens + tokens of `judge_retry_message(prompts, [])`). Question: retry turn size depends on the problems; choice: estimate it with an empty problem list. This is an estimate, not a strict bound: the problem lines are a second (truncated) copy of quotes from the answer and are not bounded by max_tokens, and `model_dump_json()` may be slightly longer than the raw model output. The per-attempt hard stop in `guarded_call` re-checks the real prompt tokens before the retry, so there is no overspend.
- Changed test assertions (old -> new):
  - test_judge_node::test_retry_succeeds_after_quote_mismatch: `BAD_QUOTE in requests[1][1]` and spotlight count 3 in it -> `assert_retry_shape` (4 messages, roles system/human/AI/human, first two identical to attempt 1, AI content parses to the rejected NoveltyOut) and BAD_QUOTE in the last message with exactly 1 spotlight block (was 3: 2 passages + 1 problems).
  - test_conflict_triggers_the_single_retry_with_a_problem_line, test_invalid_reference_then_valid_answer, test_already_done_with_a_dimension_is_a_conflict_too, test_quote_failure_and_conflict_share_the_single_retry: `X in requests[1][1]` (or joined all) -> same text in the last message plus the full shape check (rejected answer for the invalid-reference case = the NoveltyOut of the unknown-reference data).
  - test_quote_length (boundaries, truncated problem line): `requests[1][1]` -> last message via `retry_turn(chat)`, which also checks roles and the unchanged first two messages.
  - test_budget_guard_phases::test_judge_estimate...: `== 2 * one` -> `== one + worst_case(first + max_tokens + retry turn tokens)` and retry > one; bigger-context check `> 2 * one` -> `> one + retry` (retry of the small context).
  - test_prompts_and_factories: `"PROBLEM-X" in judge_retry_message(shipped, user, [...])` -> two-argument call, PROBLEM-X and a spotlight block present, original passage text absent; shipped judge_retry.md still renders.
  - test_replay_judge_script (my own new test from part 1): tolerance 1e-3 -> 1e-2 because totals print with 4 decimals.

## 2026-12-14: saturation offline check (spec 2026-12-14-stream-a-saturation-offline-check)
- New `scripts/check_saturation.py` + `tests/planner/test_check_saturation_script.py`; output docs/proposals/2026-12-14-saturation-offline-check.md. No agent/ code, settings or prompts touched.
- Question: how to open checkpoints read-only. Options: copy replay_judge's `mode=ro`; `mode=ro&immutable=1`. Choice: immutable. Reason: `mode=ro` on a WAL database creates `-shm`/`-wal` files next to the checkpoint (it did: -shm/-wal files appeared in the main checkout's runs/ during my first two runs (about 80 files modified in the last 2 hours; some may stem from earlier replay runs), before I switched); immutable creates nothing. replay_judge.py has the same side effect (not changed, not my file). The stray empty `-shm`/`-wal` files in runs/ are harmless; deleting them was refused by the permission system, so they are left for Chris.
- Question: how to define "new papers in round r". Choice: merge_node's own count (`new_papers_last_round`) for today's rule; for the alternative, papers of the pool after round r with no id (incl. alt_ids, normalized) in the pool after round r-1 that sit in the top judge_max_papers of the score ranking after round r. Rounds are the pivot's distinct round numbers, 1-based by order.
- Question: stop round when the run ended before the rule fired. Choice: report the last observed round (no counterfactual rounds are simulated); `saturated` also at the cap counts as "stop by rule" but not as an effective early stop.
- Question: lost/gained. Choice: expected/neighbour paper inside the top 30 at today's stop round but not at the alternative's stop round (lost) or the reverse (gained), counted per pivot.
- Question: Settings source. Choice: `Settings(_env_file=None)`, so .env is never read.
- Runs with no findings/plan (20 bake-off, 1 e2e) and runs whose idea is not in dev.yaml are listed under Skipped, not analysed. All 70 files took about 12 s, so no restriction to a subset was needed.

## 2026-12-14: saturation check, review fixes
- Question: how to filter the 7 single-round e2e pivots (2026-12-09, older settings). Options: compare `literature.rounds` with max_lit_rounds; a settings snapshot (none stored in the checkpoint); a data rule. Choice: data rule "today's rule fires within the observed rounds" (saturated or max_lit_rounds reached). Reason: needs nothing the checkpoints lack and is the exact condition under which the alternatives are comparable. Excluded pivots are listed in the report; tables keep them.
- Summary numbers are now emitted by the script (`summarize`), the proposal prose only references them.
- Questions: non-empty `-wal` with immutable=1. Choice: skip the db with a "WARNING: non-empty -wal" line under Skipped (an immutable read ignores the wal and would be stale).
- Tests added: lost/gained/saved counts and detail lines, exclusion list, max_rounds path of today's rule, wal skip. Removed the meaningless alt=0 case.

## 2026-12-14: dev-01 retrieval check (spec 2026-12-14-stream-a-dev01-retrieval-check)
- New `scripts/check_dev01_retrieval.py` (with `--idea`, default dev-01, so it works for other dev ideas) + `tests/planner/test_check_dev01_retrieval_script.py`; proposal docs/proposals/2026-12-14-dev01-retrieval-check.md. No agent/ node code, settings or prompts touched. Question: new script or `--idea` option. Choice: one script with `--idea`. Reason: nothing is dev-01 specific except the default and the term list (Adult/TVAE/CTGAN/LR/DCR, fixed in TERMS).
- Question: KB text source. Options: query Chroma in the script; read data/processed/*.jsonl. Choice: the script reads the processed chunk files (plain text, the index source). The Chroma store was checked once manually on a copy in scratch (98 of 98 chunks of 2508.21146 present, same 3 Adult chunks); the original was not opened.
- Question: passage scorer. The real runs cut papers over the cap by the local cross-encoder (D25), so a counterfactual without it does not reproduce the stored contexts (rebuild ok was "no" for most runs). Choice: default `--scorer local-focus` (same scorer, only passages of expected/neighbour papers scored; others 0.0), `local` (all passages, about 4 min per run on this loaded machine, 1 h for 14) and `none`. Reason: a full pass ran about 1.5 h without finishing and loaded the machine; the cut of one paper does not depend on other papers. With local-focus the E/N part of the rebuilt context equals the stored one for all 8 bake-off runs.
- Question: which runs. Choice: every stored run whose idea text equals the dev-01 idea under runs/bakeoff and runs/e2e (14 with a merged literature; 5 skipped, no literature), read with the immutable reader of check_saturation.py (imported via sys.path of the scripts dir).
- Question: the spec's (a)/(b)/(c) split does not cover "in the KB but never retrieved". Choice: reported as (d) in the proposal; options listed there (lit_top_k offline check, query formulation, ...), no parameter or prompt change made.

## 2026-12-14: dev-01 retrieval check, review fix (proposal text only)
- Reviewer: conclusion 5 and option A named only lit_top_k. Fixed: hybrid strategy's `max_chunks_per_paper: 2` and `fetch_k: 30` (config/strategies.yaml) are named as loss points too; the follow-up offline check varies all three. Question: can the stored data tell which cut lost the Adult chunks. Choice: no (findings are pooled per sub-question, not per query); reported the pooled counts (72 findings entries: 61 without a chunk of the paper, 11 with 1 to 4, none with Adult) and left the cause open. Who decides: lit_top_k section 3 (T4, Chris's go for paid repeats); `max_chunks_per_paper`/`fetch_k` not in section 3, shared config, Chris.

## 2026-12-14: LLM record/replay cache for offline demo mode (spec 2026-12-14-stream-a-llm-replay-cache)
- Setting: `llm.replay_mode` in LLMConfig (config.py), values `off` (default) | `record` | `replay`. The orchestrator adds `replay_mode: off` under `llm:` in config/settings.yaml; env override `LLM__REPLAY_MODE=replay` already works (env_nested_delimiter).
- Seam. Question: wrapper level. Options: wrap the Runnable in ChatStructuredLLM/ChatToolCallingLLM, or a ChatOpenAI subclass. Choice: `llm.ReplayChatOpenAI(ChatOpenAI)` overriding `_generate`/`_agenerate`/`_stream`, built by `llm._build` only when the mode is not `off` (off returns the plain ChatOpenAI: today's behaviour byte for byte). Reason: it sits below bind_tools / with_structured_output / with_fallbacks, so every role (main, judge, critic incl. O3, writer) and the fallback model go through it, the bound tools and schema arrive as call kwargs (part of the key for free), and no node, prompt, contract or graph changes. Retry loops, hooks and the budget guard run unchanged above it.
- New module `src/mlsec_planner/llm_replay.py` (key, serialisation, SQLite store). Question: allowed files were llm.py, config.py and agent/. Choice: one new pure helper module next to llm.py (llm.py would otherwise grow by about 200 lines). It imports nothing from the legacy path.
- Key = sha256 of canonical JSON: model ID actually called (so a fallback call keys on the fallback model), messages as role + content + name + tool_calls (name, args, id) + tool_call_id, params (temperature, max_tokens, extra_body incl. cache_control, stop, call kwargs = bound tools / structured-output function schema / tool_choice), CONTRACTS_VERSION. Message ids, usage and response metadata are excluded (they differ between a recorded and a replayed run: replayed AIMessages in history carry recorded ids). Parse-retry turns key on their own messages and replay exactly.
- Store: `paths.cache_dir/llm_replay.sqlite3`, table llm_replay(key PK, model, role, message JSON (langchain message_to_dict), input/output/total tokens, created_at). Role is informational (main/judge/critic from get_chat_model/get_tool_calling_llm), not part of the key. Never the API key or headers; test greps the db and WAL. One short-lived connection per operation, WAL, `INSERT OR REPLACE` as one atomic statement; 8 threads test. Same key recorded twice: last write wins (a re-record is wanted; temperature 0 makes identical requests give near-identical answers anyway).
- Miss: `llm.ReplayMissError(LLMCallError)`, str = "This step was not recorded for demo mode." Wrappers pass it through unchanged (not wrapped to "failed (ReplayMissError)"); `agent/planner/llm_client._run_guarded` re-raises it as `GuardedReplayMissError(GuardedLLMCallError, ReplayMissError)` so it still carries the LLMCalls and nodes handle it like any LLM failure (status FAILED, warning logged). With a fallback model configured, a primary miss tries the fallback (a miss too unless it was recorded) and the primary's ReplayMissError is raised. Stream-d can detect it with isinstance(exc, ReplayMissError) or via the `__cause__` chain; the graph itself shows status FAILED.
- Usage in replay. Question: report recorded usage or zero. Choice: zero (usage_metadata None, response token_usage dropped), recorded usage stays in the row (columns + stored message) and in scripts/llm_cache_info.py. Reason: the call costs nothing and the guard must never stop a demo run. Off/record: guard untouched (tested). Note: the guard's PRE-attempt check still uses the worst-case estimate against the budget, same as in the recorded run, but spent starts at 0, so a replay never refuses where the record run did not.
- Replay without key: `_build` uses a placeholder SecretStr and never sends a request (tested with socket.connect/getaddrinfo patched to fail). `record` still needs the key (LLMConfigError).
- Streaming (`ChatStreamingLLM`, legacy Q&A path only): not recorded; in replay `_stream` raises the miss error. Not extended.
- Determinism findings (messages that differ between two runs of the same input):
  1. `spotlight.new_boundary()` (generation.prompts, secrets.token_hex): a RANDOM 8-hex boundary in every `<<SRC-<hex> ...>>` / `<<END-<hex>>` block of the planner, judge (incl. judge_retry), designer, critic O3 and worker tool messages. Left as is (random boundaries are a security feature, tests rely on them). Handled in the key: the hex after `<<SRC-` / `<<END-` is replaced by a constant before hashing; block text and attributes still count. No collision risk: only the random token is neutralised.
  2. AIMessage ids (`run-<uuid>`) of earlier assistant turns in worker histories: excluded from the key (see above).
  3. Checked and fine: no datetime/uuid/random/time in nodes.py, messages.py, overclaim.py, worker_tools.py, designer_config.py; the only set ordering (merge sources_ok, nodes.py ~429) is sorted by a fixed order.
  4. Not in stream-a's scope, to watch when recording: the worker's retrieved passages come from the live sources. Replay is exact only if the source layer returns the same passages in the same order (sources.demo_mode with a cache from the recording run). Different search results change the worker/judge messages and miss. Recording must therefore run with the source cache filled by the same run; the orchestrator should record both caches together.
- Tests: tests/planner/test_llm_replay.py (28 tests). Script: scripts/llm_cache_info.py (read-only, groups by model and role, no text or keys printed).
- Review fix (replay cache): ReplayChatOpenAI is built with disable_streaming=True, so stream(), astream(), ainvoke() and calls with a streaming callback handler all fall back to one _generate/_agenerate call (recorded, replayed, never the provider). Test fails with disable_streaming=False. The store keeps only allowlisted response_metadata keys (model_name, finish_reason, id, system_fingerprint, service_tier, model_provider, token_usage); headers and other entries are dropped. Streaming is thus supported through the store (supersedes the earlier "streaming not recorded" note).

## 2026-12-14: legacy removal step 1, EvalRecord for verification/agreement.py

- Question: `verification/records.py` with the full `EvalRecord` (plan section 2) or a minimal
  local model with the 8 fields `agreement.py` reads.
- Options: (a) full record copy with the two Literals inlined; (b) minimal model, extra ignored.
- Choice: (a). Reason: I tried (b) first; `test_label_claims_script` appends the test record to the
  legacy `abtest.ResultStore`, which re-reads it as the full abtest record, so a minimal model
  fails that test (not to be loosened). (a) is a copy only until step 3 deletes `abtest/records.py`.
- Also: `ARXIV_ABS_URL` moved to `verification/citations.py` (parse_citations needs it);
  `generation/answer.py` imports it and the private regexes `render_with_references` still uses.

## 2026-12-14 Replay-miss signal via step_finished metadata
- Question: how does a failed node tell the app a replay miss from other failures, and what do other failures carry?
- Options: contracts field; extra event; metadata on the existing step_finished. Other failures: unchanged or {"failure": "llm_error"}.
- Choice: metadata {FAILURE_KEY: FAILURE_REPLAY_MISS | FAILURE_LLM_ERROR} (constants in events.py). Budget exhaustion carries no failure key. guarded_node_call returns a NodeUpdate (dict subclass with `.failure`) so nodes read `failure_meta(update)`; no new state key. Worker loop sets it from the caught exception. Judge: also on the kept-first-answer path when the retry hit a miss. Overclaim (O3) unchanged: it is a skip, not a node failure.
- Reason: CLAUDE.md event channel, no contracts change, no duplicate step_finished.

## 2026-12-14: Q1 security wiring, core part (spec 2026-12-14-stream-a-q1-core-security)

- Idea guard. `agent/planner/idea_guard.py`: `prepare_idea(idea, settings) -> str` runs `validate_input` with `settings.limits.max_question_chars` and `settings.security.max_token_chars`, raises `IdeaRejected(reason)` (ValueError, friendly wording about an "idea"; reasons are built in the guard, security/ untouched). No injection detection (Chris: ideas about prompt injection are legitimate). `planner_node` applies `prepare_idea` again after choosing the idea (also the Gate 1 refined idea) so unnormalized or over-long text never reaches the LLM. Question: how does the node report an invalid idea without a contracts change. Options: raise; return FAILED. Choice: log a warning (reason only, never the idea text), emit step_started/step_finished with metadata {status, reason}, return {"status": RunStatus.FAILED}, no LLM call. Reason: errors never cross a node boundary; the existing failure path (writer renders a partial report) handles it.
- Output filter. Question: filter inside core fields or expose one function. Options: (a) filter every field in `render_report_markdown`/`escape_md`; (b) final pass over the finished markdown; (c) expose `escape_llm_text` for the app and leave the report. Findings: (a) breaks 3 existing tests that pin the literal rendering of evil text (`test_report_markdown::test_untrusted_text_is_escaped`, `::test_autolinks_are_neutralised`, `tests/app/test_gate1_model::test_injection_renders_literally`), not loosened; (b) mangles already-escaped text (the filter's regexes match `\<img`, `\[x\]\(...)`) and failed 2 report tests. Choice: (c). `escape_md` leaves no live link or image in Markdown (new test renders the evil report to HTML with markdown_it: no `<img`, `<a`, `href`). BUT Chainlit 2.12.0's frontend (remark-gfm) removes backslash escapes and then autolinks `(https?://|www(?=\.))...` and `local@domain` after start/whitespace/punctuation, so backslash escapes alone did not stop links (review 2026-12-14). Fix in `escape_md` (one place): U+2060 WORD JOINER in front of every `https?\://` and `www\.` and before every `@`; neither whitespace nor punctuation nor `\w`, so neither regex matches; visible text unchanged. Alternative rejected: replacing URLs by the filter marker (changes visible text, breaks the 3 pinned tests). `agent/planner/autolink_check.autolinks(markdown)` simulates the frontend (unescape, both regexes, previous-character rule); tests assert it finds nothing for adversarial inputs (URL, www, e-mail, in `[x](..)`, `<https://..>`, `<img src=..>`, reference style, `(https://..)`). `report_markdown.filter_llm_text(text)` (filter_markdown on a copy) and `escape_llm_text(text)` (= escape_md(filter_llm_text(text))) are new. The report gets the word-joiner fix through escape_md, nothing else. If Chris wants the visible "(external link removed)" notice, the app (stream-d) calls `escape_llm_text` instead of `escape_md` on LLM/retrieved text and updates the 3 tests above: orchestrator decision.
- Fields that are LLM or retrieved text (all go through `escape_md` today; use `escape_llm_text` for them): idea, plan restated_idea/key_terms/assumptions/sub-question text, verdict reasoning, closest_work overlap/difference, quotes, open_gaps, design rationale/expected_outcome/falsified_if/threats_to_validity, compute-estimate basis/warnings, critic finding message/ref (incl. O3), report warnings, Gate 1 `error`. Excluded: config YAML (fenced, not markdown; filtering would alter values such as URLs), verdict label, template/topic/status enums, paper and passage ids (code spans), numbers.
- Quotes: display copy only. Quote verification runs on the stored unfiltered text (test: a quote containing an image link verifies, the filtered copy would not; `render_report_markdown` leaves the report model unchanged). Links inside displayed quotes are filtered too when the app uses `escape_llm_text`.
- OpenAlex: neither the planner nor app/ renders any URL (`PaperRef.url` is not read anywhere; ids are shown as text/code spans). ALLOWED_DOMAINS (arxiv.org, semanticscholar.org, doi.org) unchanged. If a card ever links `PaperRef.url`, openalex.org links would be removed: add the domain only with Chris's yes.
- Poisoned chunk: `tests/planner/test_poisoned_chunk.py` (worker tool message and judge user message): the injection phrase is in no system message, appears only inside a real `<<SRC-<boundary> ...>>`/`<<END-...>>` block of a user/tool message, the fake `<<END-deadbeef>>`/`<<SRC-deadbeef` is replaced by "[delimiter removed]", every SRC has its END.
- HELD tests, planner-path replacement (step 3 may delete the HELD tests):
  1. test_agent::test_injection_blocked_without_model_calls: not replaced: "block an injection phrase in the user's question". Reason: Chris excluded injection detection on ideas (legitimate topic). Retrieved-text injection is covered by test_poisoned_chunk.
  2. test_agent::test_invalid_input_is_rejected_friendly: tests/planner/test_idea_guard.py (empty/invisible/over-long/long-token ideas rejected, friendly "idea" wording; node returns FAILED with no LLM call).
  3. test_agent::test_canary_leak_in_answer_is_blocked: not replaced: canary leak in the answer. Reason: Chris skipped the canary, planner prompts hold no secret.
  4. test_agent::test_canary_in_tool_args_blocks_tool: not replaced: same reason; the side-effect aspect is covered by test_poisoned_chunk::test_worker_tools_are_search_only_and_an_unknown_tool_call_is_not_executed.
  5. test_injection_e2e::test_visible_injections_are_flagged_but_only_passed_as_spotlighted_data: test_poisoned_chunk (worker, judge); the ingest-flag part stays a re-point at ingest level.
  6. test_injection_e2e::test_markdown_image_exfiltration_is_stripped: tests/planner/test_output_filter_core.py (filter removes non-allowlisted image and javascript: link, keeps arXiv; report HTML has no live link or image; `autolinks` finds nothing in the rendered report prose) and tests/planner/test_autolink_check.py (Chainlit frontend autolink simulation), plus the module tests in tests/test_output_filter.py. Gap: the real browser is not run; the simulation ports Chainlit 2.12.0's two regexes.
  7. test_injection_e2e::test_canary_leak_is_replaced_by_refusal: not replaced: same as 3.
  8. test_injection_e2e::test_tool_calls_requested_by_retrieved_text_are_blocked: test_poisoned_chunk::test_worker_tools_are_search_only_and_an_unknown_tool_call_is_not_executed.
- Idea normalization (review 2026-12-14). `planner_node` now returns `{"idea": normalized}` on its success paths (PlannerState.idea has no reducer, no contracts change), so critic O3 (`state["idea"]`) and the writer (`report.idea`) never see the raw text. It is the original idea, not a Gate 1 refined one (the refined idea lives in the plan). An invalid original idea now also fails the node (FAILED, no LLM call). Test: zero-width/bidi/word-joiner idea reaches planner and O3 requests clean, report.idea clean.

## 2026-12-14: LLM replay store "database is locked" (spec 2026-12-14-stream-a-replay-store-lock)

- Cause: `_connect` ran `PRAGMA journal_mode=WAL` and schema creation on every write; the journal switch needs an exclusive lock and ignores the busy timeout. Fix: WAL and schema once per file and process (process-wide init set), writes serialised per file by a process-wide lock (shared by all ReplayStore instances), lock errors retried with jittered exponential backoff, final failure raises the typed `ReplayStoreError` (never a silent drop). Single-statement atomic writes kept. Cross-process: busy timeout plus retries.
- Question: does the record path swallow a store write error. Findings: it did not swallow it, the exception propagated out of `_generate` and failed the call after the paid response arrived. Options: (a) keep failing; (b) log and return the answer. Choice: (b), `_record` logs an ERROR ("Recording this LLM response FAILED ... demo mode will miss it", with traceback, never prompt text) and the call returns the paid answer. Reason: the response is already paid for and the live run should not die on cache I/O; the failure is loud in the log. Test: test_failed_recording_is_logged_not_silent. If Chris prefers fail-fast in record mode, change `_record` to re-raise.

## 2026-12-14: autolink_check simulator fixes (review)

- Boundary now follows the bundle: previous char is JS `\s` (explicit set, not `str.isspace`) or Unicode category P* or S*; after a rejected match the search restarts at match start + 1 (mdast-util-find-and-replace). Docstring: tests only, not a runtime check (email regex is quadratic); only the mdast transform is ported, not the micromark parse-time step. All escape_md cases still return [].
- Optional item (writer stores the raw rejected idea in report.idea) NOT done: returning `{"idea": ""}` from planner_node on rejection breaks the pinned `test_idea_guard::test_node_fails_without_llm_call_on_invalid_idea` (asserts the exact return `{"status": FAILED}`), and tests are not loosened. Alternative without touching that test: writer_node normalizes `state["idea"]` itself (needs settings; WriterDeps has none today). Orchestrator decision.

## 2026-12-14: legacy removal step 3 (spec 2026-12-14-stream-a-removal-step3)

- Deleted: agent/graph.py, agent/state.py, generation/answer.py, rag_trace.py, tools/registry.py, abtest/{gold,judge,metrics,records,report,retrieval_tuning,runner}.py, scripts/{chat_cli,split_gold,try_tools}.py, eval/{run_eval,tune_retrieval,label_claims}.py, eval/{gold_questions,gold_questions.example}.yaml, eval/target_questions.txt (eval/results kept, benchmarks/ untouched). justfile: recipes eval, eval-verification, label and the two default_* variables removed.
- Tests: whole files test_agent, test_abtest, test_rag_trace, test_retrieval_tuning, test_generation (its 3 streaming tests moved unchanged to tests/test_llm_streaming.py, Q3 keeps the types); single tests deleted in test_verification (label_claims script), test_hardening (agent turn), test_persistence (SessionState canary), test_tools_arxiv (4 StructuredTools tests). test_app_render was already gone (stream D).
- test_injection_e2e re-pointed to LocalKBClient (the planner's retrieval path): corpus fixture and ingest assertions unchanged; "retrieved by the agent" now asserts the same 5 papers and phrases in LocalKB passages; the hidden-text test replaces "no model sees it" by "LocalKB never returns it"; the ingest-flag part of the visible-injection HELD test is kept as test_visible_injections_are_flagged_at_ingest. The 3 other HELD tests are deleted per the mapping above.
- Q5 (test_legacy_isolation): test 1 left unchanged (still passes, guards against the modules coming back, but LEGACY_MODULES names files that no longer exist); test 2 trimmed to `tools` because agent/__init__ lost its exports (plan-marked edit). The plan's "removed files stay removed" replacement of test 1 NOT done, awaiting Chris (Q5).

## 2026-12-14: designer gets its previous design (spec 2026-12-14-stream-a-designer-previous-version)

- `designer_prompt(previous=...)` renders `{previous_design}`: "none" or one spotlighted block (kind="previous_design") with the design JSON and, if a config exists, the config JSON without its template's FIXED_FIELDS (template, dataset, attack for MIA). designer_node passes `state["design"]` on revision > 0 to both calls; `_design_estimate_usd` does the same. Prompt edits limited to the two authorized ones (designer_user.md, designer.md Revision and Input).
- Decision: design text and config are joined in ONE block (design JSON, newline, config JSON), per spec "one spotlight block".
- Existing test `test_shipped_stubs_render` asserted the designer prompts are DRAFT, which Designer v1.0 made false (it was already failing on this branch base); flipped to `not is_draft` and added `validate_prompts()` as the spec says.
- Spotlighting neutralises a fake delimiter in the previous rationale ("[delimiter removed]"); the injection text stays inside the single block.

## 2026-12-14: O3 replay on planted errors (spec 2026-12-14-stream-a-critic-o3-replay)

- `scripts/replay_critic_o3.py` (modelled on replay_judge.py) runs the real `run_overclaim_check` on the cases of a planted file; tests only read the dev file and synthetic files, never the held-out file.
- Contract objects without a contracts change: `NoveltyAssessment` needs a quote per closest_work, so each gets a synthetic `QuoteOut` (passage id `<paper>#synthetic`, text marked synthetic), reasoning "(synthetic assessment ...)", confidence "medium", pivot 0, judged ids = closest_work ids, source LOCAL_KB. O3 sees none of these. `ExperimentDesign.topic` is derived from the template (first topic of TOPIC_TO_TEMPLATE mapping to it); config via `validate_config` (not `load_config`, RUNNABLE is irrelevant for O3).
- Question: what is the claim of a finding. Options: ref (cut at 120 chars), the full claim (not on `CriticFinding`). Choice: `ref` with a trailing ellipsis removed. Consequence: a claim stored cut at N chars can cover at most N, so `claim_hit(..., max_claim_chars=MAX_REF_CHARS)` caps the counted sentence length at 120 for sentences longer than that (only hedged P07 is). Header says every planted overclaim is under 120.
- Question: "covers at least half". Choice: longest common contiguous run (difflib, after `normalize_for_quote_match`) >= half of the normalised sentence length; a longer claim that contains the sentence is a hit. Empty claim or sentence never hits.
- Question: when does a hedged finding "overlap" the appended sentence. Choice: the same half rule. All hedged and control findings are listed with their claim text, marked when they overlap; hedged findings on other text are listed but not counted as false positives.
- TODO(Chris): a line is refused unless it contains the header phrase "Lines marked TODO(Chris)" (the convention explanation); the report names the line numbers.
- Rubric match: category digit at the start of the message (`O3: 2 ...`); counted over hitting findings of ok overclaim runs only (a hit counts as matching if any hitting finding has the rubric number).
- A raised exception in a call is charged the worst case (as in replay_judge); a prompt error is such a row. Worst case per call = 2 attempts (MAX_ATTEMPTS) of the real prompt.
- Tests that call `main` patch `configure_logging` (it changed global logging state and broke an unrelated caplog test in the full suite).

## 2026-12-15: tests independent of planner.design_enabled (spec 2026-12-15-tests-design-enabled)

- The four test modules (budget_guard_phases, gate1_graph, literature, saturation_loop) define their module `SETTINGS` with `design_enabled=False` pinned (model_copy), instead of per-test edits: one place per file, all later `model_copy` calls inherit it.
- test_literature::test_planner_to_writer_end_to_end pinned False too (not a fake designer_llm): the test is about planner to writer without design; giving it a designer would change its scripted-LLM sequence and assertions.
- New test in test_wiring.py: settings.yaml as committed (design true) through `build_graph_deps` + `build_graph` (real client objects, no call) has designer/critic/gate2 nodes.
- Remaining red in the worktree: tests/app/test_progress_render.py (stream-d's).

## 2026-12-15: replay_judge --add-passages (spec 2026-12-15-stream-a-judge-replay-add-passages)

- Loader runs before `--config` parsing, so a bad add file fails first (setup error, exit 2). Also `--processed-dir` (default data/processed) for tests.
- Passage id: copied the 3-line `chunk_passage_id` form (`local_passage_id`) instead of importing check_dev01_retrieval (scripts are not a package).
- Finding: `NoveltyAssessment` refuses `judged papers > retrieved papers`. A paper added to the judge context that is not in the stored `literature` would make every run an error row, so the in-memory copy of `literature.papers` gets the PaperRef too (stored checkpoint untouched). Only papers, not passages, are added there.
- Quote attribution: Row.quote_ids (all quotes of the verdict, verified or not) and Row.added_cited; the Markdown sections "Added passages", "Quotes per run" and "Added passages cited per config" appear only when something was added, so the existing report format is unchanged otherwise. JSON gets `Report.added` and the two Row fields.
- Added passages are not capped by judge_max_passages_per_paper; per-paper counts after adding are in the dry run and the report. A passage listed twice, or already in the context, is "already present".
- Dry-run sample (3 contexts = gpt-5.4-nano r1 bakeoff checkpoints of dev-01/03/04, copied to the scratchpad because mode=ro creates -shm files next to a WAL database): worst case $0.0575 / $0.0559 / $0.0546, total $0.1680 for judge.md with the configured judge model.

## 2026-12-15: Gate 2 auto-answer (spec 2026-12-15-stream-a-eval-runner, part 1)

- Shared helpers in `agent/planner/`: `auto_gates.py` (`drive_graph` loops over interrupts with an answer callback; `approve_decision`: Gate 1 continue, Gate 2 approve) and `run_summary.py` (`design_summary(state)`: design_status designed/not_designed, template, config_valid, per-check critic status ok/warning/blocker, O3 status and count of LLM findings, revisions, gate2_reached = a Gate 2 decision is in the state).
- `run_planner_e2e.run_graph(..., auto_gate2=None)`: without the flag Gate 2 asks on the terminal (a/r/s). `--auto-gate2 approve`. The state JSON gets `design_summary`.
- Bake-off: its graph runner is now `functools.partial(e2e.run_graph, auto_gate2="approve")` (otherwise every bake-off run would wait for terminal input at Gate 2 since design_enabled is true); run_bakeoff's functions and tests unchanged. No design fields added to the bake-off records (not asked).
- config_valid: the config model re-validated from its own dump (designer already validates; this makes the field a real check). None for no design or prose-only design.

## 2026-12-15: scripts/run_eval.py + benchmark/stats.py (spec 2026-12-15-stream-a-eval-runner, part 2)

- Bootstrap lives in `src/mlsec_planner/benchmark/stats.py` (new module, outside agent/, as the spec allows): pure, numpy, seeded `default_rng`. Statistic = pooled mean over all runs of the chosen items; items with no observation are dropped; < 2 items gives `low=high=None` and prints "no CI"; n items and n runs are printed next to every CI (`BootstrapResult.format`).
- run_eval reuses run_bakeoff by path (`_load("run_bakeoff")`, registered in sys.modules): score_assessment, retrieved_expected, cost_by_node, check_budget, check_sources, check_out_dir, slug, `_load_e2e` and, via the e2e script, `run_graph(..., "approve", "approve")`. run_bakeoff itself is unchanged here.
- Metric populations: verdict accuracy = all non-skipped runs minus judge failures (a run that raised counts as wrong, as in the bake-off); retrieval = ok runs of items with expected ids (any expected id in the merged literature); citation = the same minus judge failures (an expected id cited with a verified quote); design reached = ok runs; mean cost = ok runs.
- Budget: `--budget-per-run` is validated against planner.run_budget_usd by the bake-off's check_budget; the cap check is per run (`spent + budget <= max-total`, micro-USD); the rest is recorded as skipped (error "max-total reached"). Dry run reports how many runs fit at worst case; its warning is worded for the eval, not the bake-off.
- No model override and no fallback switch-off (unlike the bake-off): the settings are used as committed.
- `--seed` seeds the bootstrap only (the run order is fixed, file order, idea-major). `--resamples` (default 2000) added for tests.
- Test-set guard: a benchmark path whose file name starts with "test" and no `--allow-test-set` prints only "test set: run by Chris with --allow-test-set" and exits 2, before any file is opened; the guard test uses a synthetic `test_fixture.yaml` in tmp_path.
- Out of scope, as asked: ablations. There is no worker-count setting (settings.planner.worker_max_tool_calls limits tool calls per worker; the number of workers is the number of plan sub-questions, capped at 3 in routing); agent-vs-pipeline does not exist.

## 2026-12-15: "design anyway" after ALREADY_DONE (spec 2026-12-15-stream-a-design-anyway)

- With planner.design_enabled, Gate 1 "continue" after an assessment (ALREADY_DONE) goes budget_design -> designer -> critic -> Gate 2 -> writer. Implemented as builder wrapper `_after_gate1_design` (same pattern as `_after_judge_design`); `routing.after_gate1` stays pure and still returns "writer" for that case, so the existing routing tests are unchanged. Stop, refine and a non-running state are not rerouted. Flag off: the gate1 edge is the old one (writer).
- Checked: designer, critic and O3 have no ALREADY_DONE special case; nothing refused it. Writer and Gate 2 take the design without looking at the verdict.
- Tests (test_gate2_graph.py): ALREADY_DONE -> continue -> designer -> Gate 2 approve -> writer with design in state and report; flag off -> writer; stop -> writer with no designer call; refine routes to the planner. No test expectation changed.

## 2026-12-15: targeted in-paper search + second judge pass (spec 2026-12-15-stream-a-targeted-search)

- Term filter (`target_terms.py`): NFKC, casefold, whitespace collapsed, whole-token match (`(?<!\w)term(?!\w)`), duplicates removed. Applied in `planner_node` to the LLM output and to a Gate 1 `edited_plan` (the idea of that plan is the refined idea). Dropped terms: logging warning plus one step event `planner_target_terms` (output kept/dropped). The trigger re-filters against `plan.idea` (defence in depth).
- Trigger and routing: builder wrapper `_after_judge_targeted` (same pattern as the design wrappers) sends PARTIALLY_DONE + uncovered "target" + grounded terms to node `targeted_search`. "No search yet for this plan" is structural, not a state flag (PlannerState has no room without a contract change): the second pass is `budget_judge_2 -> judge_2 -> normal routing after the judge`, which never returns to the search. A refine/pivot makes a new plan and a new pass through the judge, so it can search again once.
- The node returns a `Command(goto=...)` (nothing new -> `route(state)`, the normal after-judge routing incl. the design wrapper; new passages -> `budget_judge_2`). Needed because the choice depends on the search result, which is not in the state.
- Papers: the first 2 `closest_work` entries whose `PaperRef.in_local_kb` is true (external-only are skipped and named in the event); max 4 terms; per (paper, term) hybrid retrieval (`retrieve_lists` + `fuse`, no LLM, no reranker), Chroma `where` on `arxiv_id` plus a BM25 predicate, fetch 10, keep top 2; max 16 passages. Raw `arxiv_id` values (with version suffix) are matched to the canonical paper id through `index.metadata()`.
- Passage mapping copied from `LocalKBClient._to_response` (private method, stream B's file; same id form `<paper_id>#<suffix>`, sanitize_source_text, 4000 chars). If stream B changes that mapping, this copy must follow. RESOLVED 2026-12-15: replaced by `local_kb.chunk_to_passage`, see the last section.
- New passages are appended to `judge_context.passages` (papers unchanged: closest papers are already in it) and the extended context replaces the stored one, so the critic and the report verify quotes against it. Dedupe against the context by passage id and normalized text.
- Second pass: `budget_guard(phase="judge")` first (exhausted -> BUDGET_EXHAUSTED -> writer with the first assessment, as for any phase), then `judge_node` unchanged (its single retry rule), wrapped by `judge_second_pass_node`. A failed second pass leaves the first assessment in the state (judge_node returns no assessment) with the failure status, as today.
- Keeping the first assessment: PlannerState has one `assessment` slot and ResearchReport has one `assessment`, so the second replaces the first. No contract change. The first one (verdict, uncovered_dimension, confidence, quote passage ids, failed quotes) is in the `judge_second_pass` step events (start input and finish metadata) and in the checkpoint history. It is NOT in the ResearchReport. Smallest contract proposal if Chris wants it in the report: `ResearchReport.first_assessment: NoveltyAssessment | None = None` plus `PlannerState.first_assessment`; not done.
- Deps: `TargetedSearchDeps(settings, sink, retrieval)` and optional `GraphDeps.targeted_search` (default None = feature off); `wiring.build_graph_deps` fills it with the run's `RetrievalDeps`. The graph adds the three nodes only when `planner.targeted_search_enabled` and the deps are present.
- Setting: `PlannerConfig.targeted_search_enabled: bool = True` (code default; settings.yaml untouched, orchestrator adds the key on main). `tests/test_planner_settings.py`: `EXPECTED_KEYS` got the new key and the dump comparison is `{"targeted_search_enabled": True} | raw` so it holds with and without the yaml key (the key set check is unchanged otherwise). Once the yaml has the key the extra default dict is harmless.
- Events: `targeted_search` (terms, papers, chunks added, passage ids; metadata: skipped external/no chunks, index unavailable, second_judge_pass) and `judge_second_pass`; the UI can show them (no UI change here).

## 2026-12-15: R1, a failed or unaffordable second judge pass keeps the first assessment

- `judge_second_pass_node`: when the judge returns no assessment, the `status` is dropped from the update (only the LLM calls stay, so cost is counted); the run routes on through the normal after-judge routing (design wrapper included: PARTIALLY_DONE -> designer). The `judge_second_pass` finish event carries `warning` (status name only, plus the guarded-call failure code if any; no exception text, stack trace or keys) and `replaced: false`.
- `budget_second_pass_node` replaces `budget_guard` before judge_2: same estimate and events (`budget_guard:judge`), but when the pass does not fit it sets no status and goes to the normal routing with a `judge_second_pass` warning (`skipped: budget`). The next phase's own guard still applies the budget semantics.
- Tests: `test_budget_exhausted_skips_second_pass` and `test_failed_second_pass_keeps_first_assessment` now expect COMPLETED (previously BUDGET_EXHAUSTED / "not RUNNING") plus the warning; new test for the designer route after a failed pass. No other expectation changed.

## 2026-12-15: test follow-ups (spec 2026-12-15-stream-a-test-followups)

- Tests only, no code change, no bug found. Designer: revision 1 with `design=None` behaves like revision 0 (no previous block, "none", design produced with revision 1); previous design with `config=None` shows the design text and no config, no FIXED_FIELDS error. Replay: new sibling test asserts the ERROR record (message plus formatted exc text) has neither the API key value nor the message content; broad `except Exception` in llm.py untouched.
- Targeted search item 3 was not covered. New test: the term must occur in the user's idea to pass the filter (the idea is user input, rendered as plain text in the judge prompt, as before). What is checked is the retrieved passage that matches an injection-like term: it reaches the second judge request only inside SRC/END spotlight, a fake END delimiter in it is neutralised, and the system message does not contain the term.

## 2026-12-15: targeted search uses chunk_to_passage; N in the summary

- Question: how to drop the copied local-KB mapping and give the UI the N for the second pass. Choice: `_passage` and the local `MAX_PASSAGE_CHARS` removed; `targeted_search` calls `tools.sources.local_kb.chunk_to_passage` (cut chunks now log the INFO "chunk cut" line). Nothing else in the file used the constant or `sanitize_source_text`.
- `_summary` gets `n_papers_judged`, taken from `NoveltyAssessment.n_papers_judged` (`len(judged_paper_ids)`), the property the `label` uses for "No prior work found among N papers judged". No second counting rule, no contract change. Both `first_assessment` (event metadata) and the second-pass output carry it.

## 2026-12-15: record on success only (spec 2026-12-15-stream-a-record-on-success)

- Exception: `src/mlsec_planner/llm.py` and `llm_replay.py` were edited under Chris's one-task exception of 2026-12-15 (answer in the orchestrator chat). Nothing else outside stream A's files changed except `scripts/run_planner_e2e.py` and `scripts/run_eval.py`.
- Question: how to keep a failed record run from overwriting a working recording. Options: per-run staging sqlite file; in-memory buffer; process-wide registry. Choice: `StagedReplayStore` (in-memory, last write per key wins, thread-safe) in front of the shared `ReplayStore`, injected as optional `store=` into `get_chat_model/get_structured_llm/get_tool_calling_llm/get_streaming_llm`, `structured_client/tool_client` and `build_graph_deps(replay_store=...)`. Reason: no file to clean up after a crash, no globals, default (None) leaves every existing caller and the direct-write path unchanged.
- `llm.open_recording_store(settings)` returns a fresh buffer only in record mode, else None. `llm_replay.commit_staged(store, *, completed)` writes through `ReplayStore.put` (WAL, write lock, retry, `ReplayStoreError` unchanged; the error propagates) or, when not completed, discards and logs one WARNING with the count only. created_at is the commit time.
- End states that commit: `RunStatus.COMPLETED` only (report.status). FAILED, STOPPED_BY_USER, BUDGET_EXHAUSTED, an exception or Ctrl-C discard. A Gate 2 reject commits only if the graph path ended with status COMPLETED. Reason: a budget-exhausted or stopped run follows a path the demo would not reproduce to the end, and its answers can replace entries of a complete recording with the same key.
- Scripts: `run_planner_e2e.py` commits once at the end; `run_eval.py` stages and commits per (item, repeat) run (a commit error is logged, the record is kept). The eval wiring factory gets `replay_store=` only in record mode (two-argument factories of the tests still work).
- Not covered: `retrieval/strategies.py:187` calls `get_structured_llm("judge", settings)` without a store (in record mode it still writes directly); the app's record path (stream D) needs the same open/commit hook.
- Review fixes (same day): `ReplayStore.put_many` writes all staged rows in ONE transaction (same write lock, WAL init, retry; on exhaustion `ReplayStoreError` naming the entry count, no keys or content), `put` is now `put_many` of one row, and `commit_staged` uses it, so a failure mid-commit leaves the store unchanged. `run_planner_e2e.py` commits after state JSON and report are written; a `ReplayStoreError` is logged as ERROR (no traceback) and answered with one friendly line, exit code unchanged.

## 2026-12-15: reserved judge slots for external abstracts (spec 2026-12-15-stream-a-external-abstract-slots)

- Question: how to let external-only (unscored) papers reach the judge context without changing `judge_paper_ranking: score` or `judge_max_papers` 30. Options for the proxy: BM25 of the abstract against the plan; local embedder similarity; retrieval order (measured insufficient: 3/17/40 slots needed). Choice: BM25 (rank_bm25, already a dependency) of title plus abstract against idea, sub-questions, key_terms, target_terms, IDF from the unscored candidates; K = 5 reserved slots as a code constant `external_rank.EXTERNAL_RESERVED_SLOTS` (no settings key, config untouched). Reason: deterministic, no model load, about 0 ms; the embedder would add a model load per context build.
- K tried: 3, 5, 8 over 68 stored dev runs: no run worse by "expected or neighbour in context"; dev-05 1/11 -> 11/11, dev-02 1/11 -> 8/11 (K=5). K=5 beats 3 on dev-02 and loses fewer scored papers than 8. Table in docs/proposals/2026-12-15-dev05-context-drop.md section 5.
- Applies to the score path only (also the rerank fallback); rerank mode with a scorer is untouched (it scores everything). Unused reserved slots fall back to scored papers; chosen papers keep score-order position. BM25 caveat: with very few unscored papers (2) the IDF is 0 and the order is retrieval order; irrelevant at real pool sizes (40 to 90).
- `check_context_drop.py` gets `--compare K1,K2,...` (old vs new on all dev ideas, with CPU time).

## 2026-12-15: scripts catch every commit error (spec 2026-12-15-stream-a-script-commit-catch)

- Question: which errors around the record commit in `run_planner_e2e.py` and `run_eval.py`. Choice: `except Exception` (as the app, stream-d a2baae3): ERROR log with `exc_info` server-side, one friendly line ("Recording could not be saved; the demo cache is unchanged."), outputs still written, exit code unchanged. Reason: `commit_staged` can raise `sqlite3.OperationalError` (non-lock) or `OSError` (mkdir) besides `ReplayStoreError`. `run_eval.py` now also prints the friendly line (it only logged before). Also: `build_judge_context` docstring mentions the reserved external slots; the e2e failure test asserts 1 and 130 separately.

## 2026-12-16: replay key with per-run occurrence count (spec 2026-12-16-stream-a-replay-key-occurrence)

- Exception: `llm.py`, `llm_replay.py`, `scripts/run_planner_e2e.py`, `scripts/run_eval.py` (and tests) edited under Chris's one-task exception of 2026-12-16; it ends with the merge. The earlier worker-message fix 7c7110f stays reverted (a de facto worker-prompt change).
- Cause: every literature round of a run sends the same first worker request, so one key held only the last round's answer (INSERT OR REPLACE / staged dict); replay then fed round 1 the round-2 answer and the follow-up missed.
- Design: `llm_replay.occurrence_key(base, n)`: n = 1 is the base key (existing recordings stay valid), n >= 2 is sha256(base + "#" + n). `RunReplayStore(inner)` is a run-scoped wrapper (inner = `StagedReplayStore` in record mode, `ReplayStore` in replay mode) with a lock-protected per-base-key counter. Counter advances after a successful `put` (record) or a hit (replay), so a failed provider attempt (tenacity retry) does not advance it; a parse-level retry that re-sends the identical request does. `llm.open_run_store(settings)` returns the wrapper in record and replay mode, None when off; wired into both scripts. `commit_staged` unwraps a `RunReplayStore` and is a no-op (0) around a plain store. `store=None` and a bare `ReplayStore`/`StagedReplayStore` keep plain keys as before (the app: stream-d follow-up).
- Deviation from "put it in StagedReplayStore": the counting is a separate wrapper, because two existing tests (`test_nothing_reaches_the_store_before_commit`, `test_same_key_twice_in_one_run_last_wins`) pin the plain StagedReplayStore semantics (same key twice: last wins) and may not be changed. `open_recording_store` is unchanged.
- Accepted edge case (documented, not engineered): two PARALLEL identical requests in one run may both read the same occurrence number; record and replay can then pair their answers differently. Fallback models have other model names, hence other keys.
- Offline replay against the current cache (before re-record): dev-01 and dev-03 hit the planner and all 9 literature-worker calls (3 rounds x 3 workers; recorded entries of round 1 only reachable under the plain key), then miss at the judge call (judge context built from the replayed rounds differs from the recorded one, since round-2 and later entries were lost); status failed, partial report, zero network. Cache file unchanged (md5 checked). The re-record after the merge fixes it.

## 2026-12-16: models.fallback optional (spec 2026-12-16-stream-a-optional-fallback)

- Exception: `config.py`, `llm.py` and two tests edited under Chris's one-task exception (option 1a); it ends with the merge.
- Choice: `ModelsConfig.fallback: str | None = None`; `configured_ids()` and `choices()` skip None; price check unchanged for configured IDs. `get_chat_model` and `get_tool_calling_llm` add no `with_fallbacks` when None (structured and streaming factories go through `get_chat_model`). `llm_client._fallback_settings` now sets `fallback=None` (signature lost the unused `model` arg).
- The two named tests build their own settings copy with `test/fallback-model` (priced); assertions unchanged. Also: `test_settings_load_yaml` no longer asserts `settings.models.fallback` is truthy (it would fail once the orchestrator removes the key; main and judge assertions stay). New tests: no fallback in each factory, `choices()`, settings loading from a yaml copy without the key.
- Item 6: app/ and scripts/ have no `.fallback` use on `settings.models` (grep); only `use_fallback_model` (a bool) in scripts.

## 2026-12-16: bake-off candidate actually used as the worker model (spec 2026-12-16-stream-a-bakeoff-worker-model)

- Bug: `llm_client.tool_client(..., model=X)` used X for the price and label (`ToolLLMClientDeps.model/price`) but did not pass it to `get_tool_calling_llm`, so the worker runnable was always built on `models.main`. Introduced in ef555ad (Dec 9, bake-off script). Before the optional-fallback change (2026-12-16) the candidate still ran as the FALLBACK via `_fallback_settings`, so calls could reach it only after a main failure.
- Fix: `model=model` is passed through (`get_tool_calling_llm` already takes it). Fallback handling unchanged.
- Tests: new `test_tool_client_runnable_uses_the_candidate_model` inspects the ChatOpenAI inside the runnable; three new assertion lines in `test_model_override_affects_only_workers` (existing lines unchanged). Both fail without the fix (checked).
- Affected past runs: the Dec 10 bake-off and its rerun. Their worker calls ran on models.main (billed at the candidate's price, so recorded cost and model labels are wrong); candidate results are not valid worker-model comparisons. Chris chose option a: no rerun, main stays frozen.
- Grep: `structured_client` has no override; `replay_judge.py` and `replay_critic_o3.py` swap the model via a settings copy (`models.judge` / `models.critic`) before building the client, so the runnable does use it (no bug). No other label-only override found in agent/.

## 2026-12-16: whitespace in the idea collapsed (spec 2026-12-16-stream-a-idea-whitespace)

- Problem: `prepare_idea` kept internal newlines and indentation, so an idea pasted from dev.yaml with its line breaks produced a different planner request (and replay key) than the recording made from the YAML-folded single line (demo replay missed at the planner call).
- Choice: after `validate_input` accepts, `prepare_idea` returns `" ".join(text.split())` (all Unicode whitespace runs to one space, ends stripped). `validate_input`, its limits and all rejections are unchanged; the length check still runs on the pre-collapse text (collapse only shortens).
- Consumers: `planner_node` calls `prepare_idea` for the base idea, the Gate 1 refined idea and the stored `state["idea"]`, so plan, planner prompt, critic O3 and writer get the collapsed form; `app/idea_check.py` calls it too (no app edit).
- Existing recordings: an idea without internal whitespace runs is returned exactly as before (tested against `validate_input` on the dev-01 folded text), so keys are unchanged. Offline replay of dev-01 before and after the change is identical (11 calls, same miss at the judge, a known state until the re-record); `run_planner_e2e.py` has no custom-idea option, so the multi-line variant is covered by unit tests only.
