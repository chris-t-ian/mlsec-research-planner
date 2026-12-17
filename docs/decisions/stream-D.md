# Stream D decision log

One entry per decision: date, question, options, choice, reason. Decisions Chris made himself
are in `docs/orchestrator/specs/2026-12-14-stream-d-experiment-card-delegation.md` (D1 to D5).

## 2026-12-14 Experiment Card

### Module split
- Question: where do the card layers live?
- Options: everything in `app/render.py`; new modules.
- Choice: `card_model.py` and `card_diagram.py` (pure), `card_markdown.py` (pure, escaping),
  `card_figure.py` (plotly), `card_render.py` (chainlit). `render.py` is untouched.
- Reason: spec section 3 layers; markdown and figure stay testable without a Chainlit session;
  `render.py` is 1,100+ lines of legacy Q&A rendering.

### Check statuses of rows vs checks
- Question: how are the card's check rows derived for the quote_match row ids and for findings
  without a row id?
- Choice: `ROWS` in card_model holds the row ids per template (pinned by a test that parses
  `docs/critic-checks.md`). A finding without row id counts for its check and for every diagram
  node of that check, and is listed in the findings list; nothing is dropped.

### T1 comes from findings
- Question: derive T1 from `RUNNABLE` or from the critic findings?
- Choice: from findings only (D5). The MIA fixture carries the T1 finding the critic emits.

### Threat-model sketch edges
- Question: the spec names one edge ("released"); the sketch has five nodes.
- Choice: exactly one edge, as specified; no extra arrows (wording and structure are Chris-owned).

### Pipeline layout details not in the spec
- Run grid node: 192 x 64 at (960, 52); tags sit above top-row nodes and below second-row
  nodes so they never cross an edge; generator name is shown upper-case (TVAE, CTGAN); numbers
  use thousands separators.

### Parameter table
- The `hypothesis` and `experiment_id` base fields are rows too (iterating `model_fields`).
- `PARAM_NOTES["mia_gen_lra"]` copies the six field comments of `MIAGenLRAConfig`; a test
  compares them with the source lines. `generator_epochs` has no comment: empty cell.
- Check column: `FIELD_CHECKS` maps seeds, generator_epochs, n_members (budget), n_synthetic (N3),
  n_target_* (N2), baselines (baseline). The mapping is mine, not from the spec.

### Gate 2 wiring
- Not wired into `app/main.py`: the live app runs the legacy Q&A agent and never builds a
  `Gate2Request`; the planner graph (`agent/planner/builder.py`) has no UI entry point yet.
  `card_render.ask_gate2(request) -> Gate2Decision` is ready; wiring needs a Chainlit handler that
  runs the planner graph and resumes `Command(resume=decision)` (outside the scope of this task).

## 2026-12-14 Review fixes (after 917d7b2)

- 917d7b2 reason corrected: the first `test_card_render.py` had no Chainlit context (cl.Plotly
  needs one), which is the failure that mattered; the `os.environ` save/restore added there
  did nothing (chainlit is already imported at collection by other test modules and
  `load_dotenv` does not override). The fix is `init_http_context()`; the env restore was removed.
  The transient failure of `test_openalex_without_key_records_unauthenticated` seen in between
  was not reproducible in isolation; if it returns, it belongs to the sources stream.
- `cell()`: pipes are escaped after `escape_md`, counting the preceding backslashes, so an
  already escaped pipe is not doubled (a leading `|` no longer adds a table column).
- Revise at `revisions_left == 0`: the action is omitted (cl.Action has no disabled state) and
  the card shows "Send back to designer: not available, no revisions left".
- `FIELD_CHECKS`: C1 (estimate missing, fires on every card) is shown on the compute row only.
  `generator_epochs` and `n_members` carry C2/C3; `n_members` also carries N3.
- `not_run` has its own rank (above pass, below warning), so `check_status["overclaiming"]`
  is "not_run", never "pass", when O3 did not run and O1/O2 are clean.

## 2026-12-14 Planner wiring + Gate 1 UI

- Profile: "Research planner" is added next to the legacy profile; the legacy one stays the
  default and its code path is untouched. `on_message` dispatches on `chat_profile` after the
  rate limit (a planner run costs money, so it is limited the same way). Planner threads are
  not resumable from the history (`on_chat_resume` returns early for them).
- Loop in `app/planner_run.py` takes the gate UIs and the offload function as arguments, so it
  imports no chainlit and is tested with a fake graph. `planner_chat.offload` wraps
  `cl.make_async`. The graph is built and the wiring closed in `finally`.
- Run id `app-<10 hex>`; checkpoints `runs/app/<run_id>.checkpoints.sqlite` (constant
  `RUNS_DIR` in app/, directory created on demand). No new settings key (config is not mine).
- Budget: `initial_state` default (planner.run_budget_usd cap); no UI control in this task.
- Sources: all enabled sources (`sources=None`). settings.yaml has
  `semantic_scholar.enabled: false` (Chris, 2026-12-10), so the app and the e2e script both run
  without Semantic Scholar today; they differ only once it is enabled.
- Timeouts: an AskActionMessage / AskUserMessage that returns None (timeout) is treated as
  stop at Gate 1 and Gate 2 (notice "stopped after inactivity"), so the run ends and the
  wiring is closed instead of re-asking forever.
- Refine is hidden at `pivots_left == 0`, also on the first Gate 1 of the last pivot. This is
  stricter than core's `_parse_gate1` but matches the `Gate1Request` docstring.
- Gate 1 refine: refined idea text only (edited plan out of scope). Refine with empty text, or
  at pivots_left == 0, is rejected in the UI and asked again; at 0 the action is omitted with
  the explicit line "Refine: not available, no pivots left."
- Shared the card's evidence rendering: `evidence_entry_lines` (card_markdown) and the renamed
  public `evidence_views` (card_model); `evidence_block` output is unchanged.
- Run end: the core report Markdown when `report` is in the state, else a fixed status line
  (stopped / budget / failed); the cost line sums `llm_calls`. Exceptions show a fixed
  friendly line, details only in the log.
- Test environment: a full `just test` stalled twice while other streams ran pytest on the
  same machine (test_agent.py alone passes in 14 s); one transient failure in
  tests/sources/test_openalex.py is the one already noted above (sources stream).

## 2026-12-14 Planner progress events as steps

Step inventory (read from agent/planner/nodes.py and builder.py; `output` / `metadata` keys):
- `planner` (start+finish): in {pivot, idea}; out plan dump or None; meta {llm}, {llm_calls} or {status}.
- `gate1` (start, then finish after resume): in Gate1Request dump; out Gate1Decision dump.
- `literature_worker:<sub_question id>` (start+finish): in {sub_question}; out {papers, passages}; meta {tool_calls, llm_calls, errors}.
- tool_result `search_<source>` (inside a worker): args SearchRequest dump (query = LLM text), result {papers, passages, error: ToolError}.
- `merge` (finish only): out {papers, passages}; meta {rounds}.
- `literature_round` (builder.py, start+finish back to back): out {another_round, reason}; meta {rounds, new_papers_last_round, max_rounds}.
- `build_judge_context` (finish only): out {papers, passages}; meta {retrieved_papers, passages_reranked, passage_scorer, passage_scorer_failed, paper_ranking}.
- `judge` (start, finish twice-possible paths): in {papers, passages}; out assessment.label (string) or None; meta {retries, failed_quotes, failed_quote_reasons, dimension_conflict} or {status}.
- `designer`: in {template}; out {template, has_config} or None; meta {revision, estimate} or {status}.
- `critic`: in None; out {n_findings, blocked}; meta {revision, redesign}.
- `gate2` (start, finish after resume): in Gate2Request dump + warnings; out Gate2Decision dump.
- `writer`: in None; out ResearchReport dump; meta {status}.
- `budget_guard:<literature|judge|design>`: in {phase}; out {fits}; meta {estimate_usd, remaining_usd}.
No cost field is emitted except the writer's report (cost_usd, n_llm_calls), shown there.

Decisions:
- Whitelist per step (app/progress_model.py), typed values only: int, usd, bool, enum (regex `[a-z][a-z0-9_]*`), name (identifier-like), verdict head (regex on the label: "Already done", "Partially done", "No prior work found among N papers judged"; sources and the UNVERIFIED tail are not shown). Wrong type or unknown key is dropped. Free text of planner, gates, judge (dimension_conflict, failed_quote_reasons) is never shown.
- The only free text shown is the worker search query: URLs, key/token/secret patterns and tracebacks removed, truncated to 200 chars, then `escape_md`. Tool errors: ToolError.kind (enum) plus a fixed friendly line; the message is never shown.
- Unknown step ids: the raw id, escaped and clipped to 60 chars, as name, no payload.
- Nesting: workers, merge and the round decision sit under a lazily opened "Literature search" step that stays open across rounds and closes when `literature_round` reports no further round. A tool call sits under the worker running in the same thread (thread-local set at the worker's step_started), because tool_result carries no step id and workers run in parallel threads. So nesting is by id and thread, not by LIFO order as in the legacy ChainlitSink.
- Finish without start (merge, build_judge_context) is shown as one closed step.
- Gates: the graph interrupt ends `invoke`; on resume the gate node re-runs and emits `step_started` again, so a gate shows twice (the first closed with "Waiting for your decision." by `suspend()`, called in the wrapped ask_gate1/ask_gate2 before the gate UI). Steps still open at run end (exception, stop) are closed with "Stopped before it finished." in the `finally` of `handle_idea`.
- Threads: bookkeeping under a short lock (never held while waiting for the UI), a second lock keeps parent-before-child order across worker threads; the loop-side `suspend`/`close_all` take only the short lock so a lingering worker cannot deadlock them. One sink per run, created in `handle_idea`; `wiring_factory` now takes the sink. `planner_run.LogSink` stays in the module (unused by the app now).
- UI updates use `cl.run_sync` like the legacy sink; a failing update is logged and never breaks the run.
- Tests: global-state safe (private event loops instead of asyncio.run, `monkeypatch.syspath_prepend` for tests/planner fakes, fake `cl.Step` via monkeypatch).
- Test finding: a test module that imports chainlit at module level loads `.env` into `os.environ` at collection time (chainlit does this on import). tests/sources builds BASE_SETTINGS at collection, so it then saw OPENALEX_API_KEY and `test_openalex_without_key_records_unauthenticated` failed in the full run only. tests/app/test_progress_render.py therefore imports progress_render lazily (`pr()`); other app tests already import chainlit inside test bodies. Rule for later app tests: no module-level `import chainlit` or import of a chainlit-importing app module in a test file.

## 2026-12-14 Review fixes (progress events)
- Redaction: `(?<![A-Za-z0-9])` instead of `\b` so `OPENROUTER_API_KEY=`, `access_token=`, `db_password=` match; optional `Bearer ` before the value; scheme-less `www.` URLs and anything with `?...=` removed; known token shapes (sk-/or-, ghp_/gho_/..., github_pat_, AKIA/ASIA, JWT `eyJ`) dropped. Probes are tests.
- Judge result: a label with `[UNVERIFIED` is shown as "<verdict> (unverified)", never plain.
- `planner_run.LogSink` removed (no references).
- Env isolation: tests/app/conftest.py sets `CHAINLIT_ENV_FILE` to a missing file before chainlit's first import (its `__init__` reads that variable for `load_dotenv`), and an autouse `env_guard` fails and restores when a test leaves new environment variables. Supersedes the "import lazily" rule as the main protection; the lazy import in test_progress_render stays.
- sanitize_text is an allowlist now (replaces the deny patterns): input capped at 1000 chars, split on whitespace, only plain words (`[A-Za-z0-9][A-Za-z0-9.'+-]{0,39}`) that are not credential-shaped (known prefixes sk-/or-/gh?_/github_pat_/hf_/xox/AIza/AKIA/ASIA/eyJ/www., length >= 24, or >= 12 with letters and digits) are kept; everything else is one "[…]" marker, and the two words after a `key:` / `key=` token are dropped too (`Authorization: Basic <v>`). Linear time. Consequence: queries with markup, quotes, `@`, `/` lose those tokens; "password guessing" stays readable.

## 2026-12-14 Query display, final rules (sanitize_text)
- Kept: plain words `[A-Za-z0-9][A-Za-z0-9.'+-]{0,39}`; the credential-shape check (length >= 24, or >= 12 with letters and digits) runs per segment split at `-` and `.`, so `Llama-3.1-8B-Instruct`, `Qwen2.5-7B-Instruct`, `Meta-Llama-3-8B-Instruct` are shown. Known prefixes (sk-, or-, gh?_, github_pat_, hf_, xox, AIza, AKIA/ASIA, eyJ, www.) are checked on the whole token.
- Hyphen-grouped values: DROPPED. A token with three or more segments (split at hyphen or dot) that each mix letters and digits (`Zq9X-v7Lm-4Kp2-Wd99`, `x1.y2.z3.w4`) is credential-shaped; the known prefixes also match in the dotted form (`sk.or.v1...`). Reason: a leaked key in groups is more likely than a model name with that shape (model names have at most two such groups). Test: test_hyphen_grouped_value_is_dropped.
- The single colon form `arXiv:<id>` / `arxiv:<id>` (id = 4 digits `.` 4-5 digits, optional vN) is kept; any other token with `:` is a marker.
- Word after `bearer` (always), or after `password` / `passwd` / `token` / `secret` / `key` (case-insensitive, no colon): dropped. Deviation from the spec: for the last five only when the next word looks like a value (contains a digit or an interior capital), because the existing test keeps "password guessing" and I may not loosen it. `bearer` has no such exception.
- Secret words are matched ignoring trailing punctuation and separators (`token,`, `secret's`, `API-KEY`, `api_key`, `access_token`, `apikey`). After `bearer`, further secret words are skipped and the first other word is dropped (`bearer key Zq9X`).
- Accepted residual leaks (for Chris): (1) two-segment values with each segment under 12 chars (`Zq9Xv7Lm.4Kp2Wd`); (2) long all-letter tokens made of short parts (`abcdefgh-ijklmnop-qrstuvwx-yz`); (3) lowercase values after password/token/secret/key without digit or interior capital (`password letmein`). All are the price of keeping model names and plain queries readable.
- Unchanged: 1000-char input cap, 200-char output clip, `key:` / `key=` drops the next two words, traceback hides all, linear time (timing test now includes `bearer ` and `a-b.c-` floods).
- Gate timeout stop: the gate UI functions take an optional `on_timeout` callback; handle_idea records it and passes `timed_out` to run_end_markdown, which shows a distinct line. Core untouched.

## 2026-12-14 Legacy removal map
- Question: where does the legacy Q&A removal split between streams and what is kept?
- Options: follow the spec list literally; extend the removal to the orphaned legacy `tools/` package.
- Choice: spec list literally; the orphans (tools/ package, security/*, verification/*, streaming types in llm.py) are reported as open questions Q1 to Q4 in docs/proposals/2026-12-14-legacy-removal-plan.md.
- Reason: CLAUDE.md "never delete a test to make a change pass" and Chris-owned security guarantees; removing more than approved is not mine to decide.
- Question: owner of tests/test_app_render.py (outside tests/app, tests app/render.py).
- Choice: D, same commit as render.py. Reason: it cannot be deleted separately without leaving main red.
- Question: orchestrator assumed `get_tool_calling_llm` becomes unused.
- Finding: it stays used by agent/planner/llm_client.py; only the streaming types of llm.py become unused, and tests/planner/test_budget_guard_nodes.py imports them (stream A), so they stay for now (Q3).
- Rule for held tests (removal plan): a Q&A e2e test whose security guarantee has no planner-path test is marked HELD and is deleted only after Q1 is answered or a planner-path test replaces it (8 tests: 4 in test_agent, 4 in test_injection_e2e).

## 2026-12-14 Step 2 decisions (logged late, from review)
- Profile selector dropped: the planner-only app has one flow, so the chat-profile choice (Q&A vs planner) had no remaining purpose.
- `on_chat_resume` removed: a resumed thread cannot restore a LangGraph run (checkpoints are per run id, gates are live), so reopened threads are read-only history.

## 2026-12-14 Demo mode UI
- Wording lives in app/demo_mode.py (pure). Badge at chat start (welcome) and as run header (handle_idea); the mismatch warning only at chat start.
- Replay miss: detected by `isinstance(exc, ReplayMissError)` in handle_idea (GuardedReplayMissError is a subclass). Core nodes catch GuardedLLMCallError inside `guarded_call_in_node` and return only status FAILED (llm_client.py), so a miss inside a node never reaches the app as an exception and state carries no reason. Not detected by string or by "replay mode and FAILED" guess (stop rule (c), reported).

## 2026-12-14 replay-miss run end
- Question: error mark for a missed step, and when the worker-miss line shows. Choice: a missed step closes with error=True plus the line "not recorded for demo mode"; the worker-miss line shows only when the run finished (report or COMPLETED), never on STOPPED/BUDGET. Reason: a worker miss does not fail the run; other end states have their own line.

## 2026-12-14 Q1 security wiring, app part
- Idea check (superseded by the 2026-12-14 Q1 app finish entry: now prepare_idea): app/idea_check.py calls security.input_validation.validate_input with limits.max_question_chars and security.max_token_chars (the Q&A path's settings). The core reasons say "question"; they are reworded to "idea". Invalid: one friendly message, run_planner is not called. Valid: the normalized text goes on. The call is in one place (handle_idea); switch it to stream-a's prepare_idea when it lands. tests/app/test_demo_mode.py: the settings stub got `limits` and `security` because handle_idea now reads them (no assertion changed).
- Output filter, first attempt dropped (orchestrator decision): filter_markdown before or after escape_md either breaks existing literal-rendering tests (`\[x\]` must stay visible) or finds nothing, because escape_md rewrites `https://` to `https\://` and `![` to `!\[`. At every escaped render point the guarantee is escape_md; no filter code ships in app/.
- Render points (all escaped through escape_md, none unescaped): Gate 1 view (idea, restated idea, key terms, sub-questions, queries, assumptions, verdict, quotes, error); Gate 2 card (title, lead, rationale, expected outcome, falsified-if, threats, finding messages, critic and parameter table cells, evidence overlap/difference/quotes, error); run-end report (core render_report_markdown, escaped in core; its config YAML is a fenced block); progress step lines and tool output (sanitize_text allowlist, then escape_md). Unescaped free text rendered as markdown today: none.
- Tests (tests/app/test_safe_text.py): per render point, an injected image, link, javascript: link, bare URL, www. address, e-mail and HTML tag parse (markdown-it, commonmark) to no image, link or HTML node, and contain no unescaped `://`, `www.` or `@` (GFM autolink literals; linkify is not installed, so these are checked textually). The checker is itself tested to fail on live links.
- arXiv links: the app builds no paper links itself; escaped paper text stays literal (not clickable), as before.

## 2026-12-14 Q1 app finish

- Question: app-local escapes and idea check. Options: keep local copies / use core. Choice: all render points already import core escape_md (no local copies existed); sanitize_text ends in escape_md. check_idea now calls core prepare_idea; Gate 1 refined idea and Gate 2 feedback go through check_idea (reject: friendly message, ask again). Reason: spec items 1 and 3; autolink-safe output verified by autolinks() in tests/app/test_safe_text.py.

## 2026-12-15 targeted search and second judge pass steps
- Question: how to show the new step payloads. Choice: both are top-level steps. targeted_search shows terms (new kind `words`: at most 5, each through sanitize_text and clipped to 60), papers as a count (the event carries a list; new kind `count` = length), chunks added and two flags; paper and passage ids are not shown. judge_second_pass shows passages, failed quotes, replaced, skipped, failure (enum) and, when replaced, "first -> second" (or "unchanged") from the summary verdicts.
- Question: the core warning string. Choice: never shown (it embeds a status and may grow detail); replaced False shows a fixed line keyed on `skipped == "budget"` or else "the pass failed". Reason: spec item 2.
- Question: verdict wording (revised after review). CLAUDE.md allows only the three verdict forms, and the summary has no N. Choice: the second pass shows a verdict head only for already/partially done; no_prior_work_found shows no head (the judge step the second pass runs emits its own label with N). The head gets " (unverified)" when failed_quotes >= number of quotes (same logic as `verified`). Never "novel".

## 2026-12-15 second-pass head for no prior work found (updates the verdict-wording entry above)
- Question: the summary now carries `n_papers_judged` (92cc154), so can the second pass show an NPWF head again? Options: keep no head / build it from N. Choice: `_verdict_of` builds "No prior work found among N paper(s) judged" exactly as `NoveltyAssessment.label` (singular for 1) when `n_papers_judged` is an int, not bool, 0 to 999999; otherwise no head, as before. NPWF never gets "(unverified)" (verified by definition); already/partially done keep the rule unchanged. Never "novel". Reason: spec 2026-12-15 stream-d second-pass NPWF N; supersedes "no_prior_work_found shows no head".

## 2026-12-15 app recording commits only on a completed run
- Question: where to stage and commit. Choice: handle_idea opens `open_recording_store(settings)` after the idea check (None outside record mode), passes it to `build_graph_deps(replay_store=...)` via wiring_factory, and in `finally` calls `commit_staged(staged, completed=state status is COMPLETED)`. Error, stop, budget, replay miss, setup error and cancellation leave state None or non-COMPLETED, so the buffer is discarded (the discard runs synchronously, no await, so a cancelled task still discards). Only the commit is offloaded.
- Question: commit error. Choice: `ReplayStoreError` is logged without content and the fixed line RECORD_COMMIT_ERROR is sent after the run-end report, which stays shown.
- Session hooks: the app has only on_chat_start and on_message (no on_stop / on_chat_end). Chainlit 2.12.0: a stop cancels the handler task (socket.py:290-296), so CancelledError reaches `finally` and the buffer is discarded. A disconnect does not cancel (socket.py:256-286 runs on_chat_end and clears the session later): the run continues and commits on its real final status. Harmless. Only a faked CancelledError is tested.
- Commit errors (review fix): the commit catches Exception (ReplayStoreError, sqlite3.OperationalError, OSError), logs with exc_info server-side, and shows only the fixed line, so no path or exception text reaches Chainlit. Status compared with `==` (StrEnum, survives a string round-trip).

## 2026-12-16 app uses the per-run replay store
- Question: how the app gets per-run occurrence keys. Choice: handle_idea calls `open_run_store(settings)` once per idea submission (record and replay; None when off) and passes it as `replay_store` through wiring_factory exactly where the staged store went. Reason: spec 2026-12-16 stream-d app run store; plain keys would replay round 1 for every literature round.
- Question: commit in replay mode. Choice: the commit block is gated on `replay_mode == "record"`, so replay never calls commit_staged (it would be a no-op anyway). Record mode unchanged: `commit_staged(store, completed=...)` only commits for COMPLETED, any commit error gives RECORD_COMMIT_ERROR. Replay miss still ends via the existing ReplayMissError path.
- Tests: existing fixture now patches open_run_store (assertions untouched); new tests: one store opened per run (two runs, two stores, no commit in replay), off mode passes None to build_graph_deps.

## 2026-12-16 recording check at start and per-step miss wording
- Cause found (diagnosis): the failing app read a worktree data/cache without llm_replay.sqlite3; requests were identical to the script's (planner key unchanged), so recordings stay valid.
- Question: how to check the recording. Choice: demo_mode.recording_problem(replay_mode, cache_dir) uses `ReplayStore.entries()` (read-only; only on an existing file via is_file, never creates). Missing file, file without table, empty store or unreadable file all give the friendly "No demo recording found in <dir>" message; welcome() shows it after the badge, only in replay mode. No src/ change.
- Question: step wording. Choice: ProgressSink.replay_miss_step keeps the kind of the first missed step that is not literature_worker; run_end uses "The <step> step was not recorded for demo mode, so the run stopped there." for a failed run with such a step, else the old lines (REPLAY_MISS_LINE, worker line) unchanged. planner_chat reads it via getattr so sink fakes without it keep working.
- Tests: the existing demo-mode chat fixture got a `paths` stub and a patched recording_problem (setup only; no assertion changed); new tests cover missing/empty/table-less/non-empty store, off/record, welcome, sink step, planner vs worker wording.

## 2026-12-16 progress in time order, collapsed, with a live status line
- Cause (chat DB evidence): messages took the current step (the on_message run step) as parent, progress steps were top-level, so a gate sat under the run step near the top while progress grew at the bottom. Tool rows were top-level too: the worker was kept in a threading.local, which is not inherited by the threads a worker starts.
- Question: where do messages go. Choice: `placement.detach_from_run_step()` (clears chainlit's `local_steps`) at the start of handle_idea, so messages are top-level like the progress rows; both share the parent (none) and read in time order. Reason: no core change, covers every message kind including Ask*.
- Question: collapsing. Choice: the worker is kept in a ContextVar (copied into executor threads); a tool call without a worker context goes under the only open worker, else under the literature group, never top-level. The group closes with a counts-only title ("Literature search - 3 rounds - 27 papers", from literature_round count and the last merge papers). Other steps stay single rows: existing tests pin Planner / Gate / Judge as top-level rows (and the close counts), and each is one row already; a phase wrapper would change those assertions, so it is not built.
- Question: title wording. Choice: " - " instead of ": " and "," so the title is avatar-safe. `avatar_safe(name)` runs on every step name at the sink ("Budget check (literature)" -> "Budget check - literature", "Novelty judge, second pass" -> "Novelty judge - second pass", escape backslashes dropped). step_info names are unchanged (their tests stay).
- Question: status element. Choice: one `Status` step (ChainlitStatus): no end while running (Chainlit shows it as running), end set at a gate ("Waiting for your decision."), at the end ("Finished." when the writer finished and no replay miss, else "Stopped before it finished."). A new top-level row moves it to the bottom (remove + send again); activity text updates in place. Text only from fixed strings, the round counter, max_rounds (typed, 1..99) and the worker suffix through sanitize_text. TaskList not used: it is a pinned page element, not a bottom row. Not verified in a browser (no chainlit server started); the motion depends on Chainlit's rendering of a step without end.
- Tests: tests/app/test_progress_order.py (real handle_idea, real cl.Step/cl.Message, only the emitter and Ask* widgets faked; two Gate 1s and Gate 2). tests/app/test_progress_render.py: FakeLayer.close got the optional `title` argument (no assertion changed).

## 2026-12-17 UI redesign package 1: panel spike app built; K answers pending from Chris
- Built `tests/app/manual/panel_spike_app.py` (fake data, no core import, not collected by pytest), a minimal `public/elements/ResearchPanel.jsx` (props and React only, S2 tokens absent) and `rp-` rules in `public/custom.css`. Each K1 to K7 check is one button on the welcome message.
- Choices: panel element has a fixed id and every update uses a new key (counter based); K4 toggle uses `ElementSidebar.set_title("canvas")`; K5 callback is a button on a normal message while an `AskActionMessage` is pending. No K answer is known yet; nothing else of spec section 13 touched.

## 2026-12-17 UI redesign P0: section 7 wording in the chat UI (rulings R1 to R5)
- R1: no panel yet; gate messages keep full content in the chat with the new headings, labels and button texts. Sentences pointing to the panel are left out (P1). Gate 1 verdict text names no panel; the head is the assessment label without its "(sources: ...)" tail, escaped, first letter upper case.
- R2: `developer: bool = False` on `gate1_markdown`, card builders; call sites pass False. Developer view = today's detail (pivot header, topic key, question ids, revision breadcrumb, check ids, bounds, `experiment_id`) plus "Technical details".
- R3: milestones not built (P1). Gate 1 "refine N more times" sentence is only in the after-verdict text, not on the first pass (refining counts as a pivot only after a verdict).
- Label maps (TOPIC_LABELS, humanize fallback) live in card_model (pure); gate1_model imports them.
- Card title: `card_title(config)` from typed attack/generator/dataset through label maps (mia_gen_lra: "Gen-LRA membership inference on TVAE synthetic data (Adult)"); stub templates use TEMPLATE_LABELS; prose-only unchanged. Breadcrumb is "Experiment plan" (+ " · Revision n of m", m = revision + revisions_left, only when revision > 0); the old breadcrumb is `technical_breadcrumb`.
- Parameters: `ParamRow` gained label, group (designer/fixed/meta), range_text (words, never a regex) and check_plain (check names instead of row ids). `experiment_id` and `hypothesis` stay in `card.params` with group "meta" (so rows still come from iterating `model_fields`), but the user tables skip them; the developer "Technical details" block lists every field with value, regex bound and set-by. PARAM_NOTES and the threat sketch are untouched.
- User-view finding lines show the plain check label and strip the leading "T1: " row id from the message; developer view keeps both. Check table uses `plain_label`.
- Existing security tests (test_safe_text card cells) now set group="designer" on their hostile row so the hostile values are still rendered into a table cell; assertions unchanged.
- Gate 2 text (`card_markdown.actions_text`): "The experiment plan is ready for your review: P checks passed, W warnings, B blockers. Nothing was executed." plus "You can send it back to the designer N more time(s)." or the revise note ("Sending it back to the designer is no longer possible."; section 7 gives no wording for this case, chosen to mirror "Refining is no longer available."). Panel sentences left out (R1). Gate 2 buttons unchanged (Approve / Send back to designer / Stop): section 7 only renames Gate 1 buttons. Gate 1 buttons: "Start the search" / "Design anyway" by `design_anyway` (an assessment is present), actions stay `continue`/`refine`/`stop`.
- Name: the header is the logo in public/ (the config name was done on main); logo_light.svg and logo_dark.svg now read "MLsec Research Planner" (aria-label and text). WELCOME in planner_chat rewritten in section 7 vocabulary (no "Gate 1/Gate 2", verdict form "no prior work found among N papers judged").
- R4/R5: chainlit.md rewritten. Wording guard tests/app/test_wording_guard.py scans every string constant in app/*.py (AST, docstrings excluded), chainlit.md, config.toml and the logos. It matches the whole word "novel" (regex \bnovel\b, case-insensitive), not "novelty": "novelty verdict" and the step "Judging novelty" are pinned by existing tests and are the noun of the allowed verdict wording. The guard file is not scanned itself. It also rejects the old product name.

## 2026-12-17 UI redesign P1: workspace panel (rulings R1 to R5, spike K1 to K7)
- K1 (no live updates): the panel is updated only at run start (row 2), at the gates (rows 4, 8, 10) and at the run end (rows 12 to 14). Rows 5, 7, 9 and 11 do not touch it; the chat milestones and the status row carry those states. No phase_model / stepper. Every update uses a new key `f"{run_id}:{rev}"` and the same element id; the JSX has no local state and takes the selected tab from `props.selected` (`Tabs key={rev} defaultValue={selected}`). Title "Research workspace" (default width).
- K2: the JSX uses only `Tabs`, `Badge` and plain elements (native `details` for "Technical details", no accordion import) plus `rp-` classes in public/custom.css with theme variables. A static test rejects any class not starting with `rp-`. Not checked in a browser (no node, no server): Chris's click-through checks AC12 and the render.
- Spike: its element file is renamed `SpikePanel.jsx` (the spike app keeps working with the old props); K6 hint text fixed as ruled.
- Question: where the developer flag lives. Choice: `planner_chat.developer_view()` reads `cl.user_session` (False without a session); `main.py` sends one `cl.ChatSettings` Switch "Developer view" at chat start and `@cl.on_settings_update` sets it. The flag is read once per run in `handle_idea` (a change applies to the next run). Fixtures that pin step rows patch `developer_view` to True; no assertion changed.
- Question: quiet user view. Choice: `QuietLayer` (no rows) is the sink's layer in the user view, so status, counters, replay-miss tracking and the literature milestone keep working; developer view uses `ChainlitLayer` as before.
- Question: gate messages and text copies. Choice: `ask_gate1` no longer sends the plan Markdown; `handle_idea`'s gate closures call `sink.suspend(before)` where `before` sends the collapsed text copy step ("Research plan - text copy"; after a verdict "Research plan and verdict - text copy"; "Experiment plan - text copy" plus one short "Diagrams" message with the Plotly figures at Gate 2), so the order is text copy, status "Waiting for your decision.", gate message (AC3). `ask_gate2(request, on_timeout, card=None)` still builds and shows the card itself when no card is given (existing tests and `send_card` keep working). The second name for the verdict copy is mine (section 8 row 8 says "text copy updated").
- Gate message texts: section 7 wording unchanged; the case "no refinements left on the first pass" has no wording in section 7, chosen: "Your research plan is ready. It is shown in the panel on the right. Start the search with this plan or stop. Refining is no longer available." `request.error` is shown (escaped) above the gate message and stays in the text copy.
- Milestones (`milestones.py`, fixed wording plus typed counts): "Plan approved. Searching the literature." / "Idea refined. Planning again." / "You chose: design anyway." / "Experiment plan approved." / "Sent back to the designer (revision n of m)." (n = card.revision + 1, m = revision + revisions_left) from the gate closures through `sink.say`; "Search finished: R rounds, P papers." from the sink at the last `literature_round` (counters already tracked); "Verdict: <head>." once per run at the first of: Gate 1 with a verdict (head = `verdict_head(label)`), designer start (head from the whitelisted judge output via `judge_head`), run end (assessment label). A milestone sent from an event thread moves the status row below it again.
- Stop banners: `StopReason` maps to the fixed chat lines (run_end STATUS_LINES, TIMEOUT_STOP_LINE, RUN_FAILED for an exception, REPLAY_MISS_LINE, SETUP_ERROR, "ended without a final status"); no exception text is ever passed. `SETUP_ERROR` moved from planner_chat to run_end (same text, still importable from planner_chat). Setup errors raised after the panel was opened (the wiring is built inside `run_planner`) close the panel again; a rejected idea never opens it. A cancelled run (stop button) shows "stopped at your request".
- Props: `rev` and `v` in props; free text through `panel_text` (Cc, Cf, Cs removed, tabs and line breaks to spaces, capped, no escaping). Caps per field in panel_model (idea 1000, text 800, short 200, ids 200, quotes and overlap 400, error 500), at most 10 evidence entries, 5 quotes, 30 findings. Size guard: if the props exceed 200 KB the evidence, then findings, then experiment detail, then everything but the banner is dropped with the fixed marker "More entries are in the report." (the contract bounds make this unreachable in practice, it is pinned by a test).
- Verdict help lines (one fixed sentence per verdict type) and the panel headings are mine, not Chris-owned wording; the verdict head is `NoveltyAssessment.label` (AC13). Row 12 shows only the banner "Finished" (Report tab is P2).
- R5: autolink-safe tests for `card_markdown(developer=True)`, `gate1_markdown(developer=True)`, gate messages with a hostile error, milestones and the text-copy steps (tests/app/test_safe_text.py).
- Wording assertions changed (section 7 gate messages with panel references): test_gate1_model.py::test_first_pass_renders_every_plan_field (FIRST_PASS_TEXT gained "It is shown in the panel on the right."), ::test_verdict_block_and_design_anyway ("Verdict: Already done. You can design" -> "... Already done. The closest work and the quotes are in the panel (tab Verdict). You can design"), test_card_model.py::test_gate2_text_counts_and_revisions ("review: " -> "review (tab Experiment): ").
- Self-test app: tests/app/manual/panel_selftest_app.py (hostile fixture in every free-text field, real PanelController and ChainlitPanel); a test builds its views offline.

## 2026-12-17 P1 review fix: one panel update right after each gate decision (orchestrator ruling)
- Because of K1 the banner would stay "Waiting for your decision" through the search and the redesign. One update right after each answer (still "at the gate"; same lock, same failure handling): Gate 1 continue -> "Searching the literature" (first pass) or "Designing the experiment" (design anyway); refine -> "Planning again" with the Plan tab cleared; Gate 2 approve -> "Writing the report"; revise -> "Revision in progress. This is the previous version."; stop (either gate) -> the stop line (user, or the timeout line when the ask timed out).
- Selected tab unchanged, except on refine: the Plan tab is cleared to the refined idea (or the old idea when none was given) and the old verdict and experiment are removed too (they belong to the old plan), so the tab goes to Plan; the next Gate 1 fills it. Banners are fixed strings in panel_model; test_progress_order's expected update sequence grew accordingly (own test of this package).
- Review item 4: topic and check labels, question labels, row ids and check rows also pass `panel_text`.

## 2026-12-17 P1 fix: run end follows the final status; no check ids in the user compute row
- The writer step also runs for a run stopped at a gate, so "writer finished" is not "completed". `handle_idea` sets `sink.completed` from the final state's status (only COMPLETED is "Finished."; else "Stopped before it finished.") and `end_panel` uses the status alone (a report no longer implies completed). `PanelController.stop` skips an update whose stop line is already shown.
- `ComputeRow.check_plain` ("warn · budget") is used in the user view; the id form stays in the developer view. Open finding, not changed (existing tested behaviour, Chris-owned wording nearby): the Plotly diagram tags still show row ids such as "warn · N3" in the user view "Diagrams" message.
- Diagram tags (section 7, ruled by the orchestrator): `pipeline_spec(card, developer=False)` and `card_elements(card, developer)` derive the tag text from the plain check label in the user view ("warn · sample size"), row ids only in the developer view. DiagramSpec still holds only typed values and static wording. Changed assertion: test_card_diagram.py::test_tags_follow_statuses (user-view call: "warn · N3" -> "warn · sample size", "block · B1" -> "block · baselines", "pass · sample_size" -> "pass · sample size"; the original id assertions now run with developer=True).

## 2026-12-17 UI P1 polish (five items, one commit each)
- Item 2: parameters (both groups), critic checks and the developer "Technical details" fields are stacked `rp-row` blocks (bold label, value, "Allowed: ...", "Why: ...", check badge); no table in the JSX. `.rp-root` has `overflow-wrap: anywhere`, `max-width: 100%`, `min-width: 0` and `overflow-x: hidden` (a safety net; content wraps instead of clipping). Static tests: no table tags or `rp-table`, no overflow-x scroll, nowrap, fixed widths or grid/table display in any rp- rule. Not checked in a browser (Chris's click-through).
- Item 1: rp- classes only (K2). Header is a callout with the demo badge; title, breadcrumb, lead, callout banner, counts as badges, verdict head, numbered question cards with "Queries" and "Why", quotes indented with a "verified" badge or a struck text with a "not found in source" badge. Heading "Sub-questions" in the panel became "Questions" (spec wording); the chat text copy keeps "Sub-questions" (tested, Chris-owned wording nearby).
- Item 3: "Show panel" `cl.Action` on `send_milestone` (every milestone, including those from event threads) and on the run-end message; never on an AskActionMessage (static test). Callback `main.on_show_panel` -> `planner_chat.show_panel`: reads the controller from `cl.user_session` (key `research_panel`), `PanelController.reshow()` re-sends the CURRENT view under a new key via `apply` (same lock, same failure handling, no LLM, no core call). No panel, or a panel that never opened (failed first send): the fixed line "The workspace is only available while the run is open." A setup failure clears the session entry. Existing test fakes of `cl.Message` got `**_k` (constructor only, no assertion changed).
- Item 4: `gate1_model.strip_sources` (plain) is the one helper; `verdict_head` (chat) wraps it with escaping and capital; panel verdict head and the Experiment tab verdict line use it unescaped through `panel_text`. The chat Gate 2 text copy's "Verdict:" line (card_markdown) is not part of the spec and keeps the tail.
- Item 5: `card_model.plural` / `times`; used in the Gate 2 text ("1 check passed, 1 warning, 0 blockers", "1 more time"), the card header counts line, the panel refine note and new `count_labels` (panel props, rendered as badges).
- Changed assertions: test_panel_model.py::test_verdict_head_equals_label_for_all_three, ::test_gate1_with_verdict_row_8_head_is_the_label, ::test_gate2_row_10_selects_experiment_and_takes_verdict_from_request (head == panel_text(label) -> head == panel_text(strip_sources(label))); test_card_model.py::test_gate2_text_counts_and_revisions ("1 warnings" -> "1 warning").

## 2026-12-17 UI P1 fix 2 (four items, one commit each)
- Item 1: `PANEL_MIN_GAP_S = 1.2` in panel_render. `PanelController._respect_gap` waits INSIDE the send lock until the gap has passed since the previous send finished; the view is built after the wait, so a queued update always sends the newest state (coalescing by construction). Clock and sleep are injectable (`min_gap_s`, `clock`, `sleep`); the first update never waits; a failed send also starts the gap. The gate handlers already awaited `panel.gate1/gate2` before `sink.suspend` and the ask, so the wait now happens before the buttons appear (tests with a fake clock). tests/app/conftest.py got an autouse fixture setting `PANEL_MIN_GAP_S` to 0 so the other controller tests do not wait real time (no assertion changed). Cost: a gate can appear up to 1.2 s later when it follows a decision update closely. Not browser-checked (orchestrator re-measures).
- Item 2: chosen option: the status step is created with `default_open=True` (verified in chainlit 2.12.0 `Step.__init__`, wire key `defaultOpen`); the output text is visible under the header while running, at gates and at the end; name stays "Status" (avatar-safe), one row, order unchanged. The "Using/Used" prefix is left to the orchestrator (.chainlit/translations).
- Item 3: `send_with_panel_action` (milestones, run end, and the error / replay-miss end lines when `panel.opened`) sends the new message and then calls `Message.remove_actions()` (-> `Action.remove()`, event `remove_action`, 2.12.0) on the previous one, kept in `cl.user_session["show_panel_message"]`. A failing removal is logged only. Setup errors and a never-opened panel get no button. Never on a gate ask (static test stays).
- Item 4: stale comment in public/custom.css fixed; the run-end action test was written together with item 3 (tests/app/test_show_panel.py::test_the_run_end_message_carries_the_action).
- Changed assertions: none (all additions).

## 2026-12-17 UI P1 fix 3: panel element display="side"
- Item 1: `ChainlitPanel.show` builds `cl.CustomElement(..., display="side")` (`ElementDisplay = Literal["inline","side","page"]`, chainlit 2.12.0 element.py). The frontend effect (index-B2u6IBgX.js, message list) only calls its sideView setter when the list of side ids changed or a side element object is a new instance; so with a side element present, unrelated element sends (Plotly figures) leave the sidebar state alone, and after the user's X close they do NOT reopen it (same ids, same object identities). Our own update (new element instance) reopens it, as before.
- Title observation (from the bundled JS, not measured in a browser): the effect sets `title = elements[last].name` = "ResearchPanel", and `set_sidebar_elements` keeps the previous sidebar title (`Y?.title || ""`). Our `set_title("Research workspace")` is sent before; the element events and the effect run around it, so the user will most likely see "ResearchPanel" (at least after the first update). Reported, JSX file not renamed.
- Item 2 choice: one fixed element id `PANEL_ELEMENT_ID = "research-panel"` for every run of a session (frontend `element` handler replaces an element with the same id in place; the list is per websocket session), instead of removing the old element per run. `ChainlitPanel.close` (setup failure) additionally calls `CustomElement.remove()` (event `remove_element`) so no side element stays behind; a failure there is logged by the controller as before. After a normal run the panel element stays (needed for "Show panel" and the X/reshow behaviour).
- Item 3: PANEL_MIN_GAP_S left at 1.2 s: whether in-place updates make it unnecessary can only be measured in a browser (the orchestrator re-measures); no test can show it.
- Changed assertions: none (the fake `cl.CustomElement` in test_chainlit_panel_uses_one_element_id... got a `remove` method for the close path). New tests: panel element display side; two runs one id; planner_chat uses the shared id; close removes only the panel; card elements are inline.

## 2026-12-17 UI P2 item 1: live stepper
- Phase model: `app/phase_model.py` (pure) with `PHASES` and `PhaseTracker` per spec section 6. Events come through a new optional `phase` callback of `ProgressSink` (kind started/finished, step id, input or output, metadata; failures logged, never raised). Gate and run signals come from `planner_chat` (`gate1_open/decided`, `gate2_open/decided`, `stop`, `complete`), called BEFORE the matching panel update so the update carries the new stepper. No new core event field was needed: "refinement n of 2" is the `pivot` of the planner step input, "round r of m" the round counter and `max_rounds` metadata, "n rounds, P papers" the `merge` output, "revision n of m" the Gate 2 card (`revision + 1`, `revision + revisions_left`; the designer start event has no revision).
- Stop rule: the stopped phase is the first phase after the last done one (budget exhausted before the designer: design stops, a writer that ran for the stopped run does not show a running report; replay miss: the running phase). Earlier phases that never ran stay pending.
- Coalescing: `PanelController.phases_changed()` (any thread) schedules at most ONE flush task and returns at once (the worker never waits for the gap; `run` only creates the task). The flush waits for the gap outside the send lock, then sends the newest stepper (read at send time), or nothing when a gate update already carried it. So a gate update is held at most one gap behind the previous send, never behind a stepper update. Every update (gate or stepper) stamps the newest stepper in `_stamp`.
- Tab choice: a stepper-only update would remount the Tabs (`key={rev}`) and drop the user's tab. New prop `select_rev` (rev of the last change of plan, verdict, experiment or selected tab) is the Tabs key; banner and stepper updates keep it (spec section 8: tab changes only with a new artefact).
- Changed assertions (pinned old behaviour "panel updated only at gates"): `test_panel_is_updated_only_at_start_gates_and_end` and `test_decision_updates_the_panel_once_with_a_fixed_banner` (via `_panel_after`) now ignore updates that changed only rev, phases or select_rev (`without_stepper_only_updates`); the key sequence is still checked on all updates.
- JSX: `Stepper` renders label, status word and typed note as text; classes `rp-stepper`, `rp-phase*` in `public/custom.css`.

## 2026-12-17 UI P2 item 1 review fixes
- `without_stepper_only_updates` (test helper) drops an update only if it equals its predecessor except rev, select_rev and phases AND its phases differ; identical duplicates are kept, so a double send fails the pinned lists.
- "round r of m" from round 1: `PhaseTracker.seed_max_rounds` is fed in `handle_idea` from the typed `settings.planner.max_lit_rounds` (read only; `getattr` because test settings stand-ins have no `planner`); `max_rounds` of a finished round still overrides it.
- `PanelController._ended` (set first in finish, stop, close): `phases_changed` schedules nothing and a waiting `_flush_phases` returns without sending after it.

## 2026-12-17 UI P2 item 2: citations and LaTeX cleanup
- Item 1 (citation labels). PaperRef source: the invoke result at a gate interrupt already carries the state values (`judge_context`, `literature`; checked with the real graph at Gate 2, the snapshot `graph.get_state(config).values` has the same). `planner_run.drive_graph(on_papers=...)` reads `papers_in_state(result)` (judge context papers first, then the merged literature; snapshot as fallback) before each gate is asked and calls the callback (a failure is logged, the gate is asked with plain ids). `planner_chat.handle_idea` keeps a per-run `CitationStore` (`app/citations.py`) and hands `store.current` to the panel and to the text copies. No change in src/, config/ or contracts.py; no LLM request is touched.
- Label forms as in the spec. The label itself has no parentheses ("Ward et al. 2025"), it is the closest-work heading; in running text an id becomes "(Label)". Family name: last token of the first author string, or the part before a comma ("Ward, Alice"); only letters, marks, digits, `'`, `.`, `-` survive (so `<`, `/`, `@`, `[`, brackets and control or bidi characters never reach a label); 40 characters at most. Count of authors decides the form (a first author without a usable name falls back to the title; two authors with an unusable second name give "X et al."). Title fallback: 60 characters with ellipsis, then the plain id.
- Duplicates: the optional "a", "b" suffix IS implemented ("Ward 2025a", "Ward 2025b" in paper-list order, first occurrence of an id wins; alt ids share the label of their paper).
- Id replacement ("(Label)", whole token: not preceded by `[\w:./-]`, not followed by `[\w-]` or `.`/`:`/`/` plus a word character, so a sentence-final period still matches) is applied to overlap, difference, restated idea, hypothesis (card lead) and the design text, NOT to quotes (a quote stays what the source says). The verdict label and its "(sources: ...)" tail are untouched (stripped as before).
- Panel: `EvidenceItem.label` (heading) next to `paper_id`; `PanelView.developer` (new prop) lets the JSX show the plain id under the heading in the developer view only. Chat copies: heading `**Label**`, developer view `**Label (id)**`. Without citations (unknown paper, no state) everything is the plain id as before.
- Run end: the report comes from core (`render_report_markdown`, src/ is off limits) and keeps its ids; only the gate views and text copies are changed.
- Changed assertions: none in item 1.
- Items 2 and 3 (LaTeX cleanup, tests). `app/display_text.py` (pure) `latex_segments` -> styled plain-text segments, one bounded scan (input cut at 50,000 characters, windows of 1,000 / 200 characters for math and optional arguments, depth 6 for nested math arguments, every step advances; an internal failure falls back to the text without commands). Italic: `\emph`, `\textit`, `\textsl`; bold: `\textbf` (the innermost command wins, no combined style). Removed with their argument (and `[..]`): cite family, ref family, label, begin, end; a blank next to a removed citation is dropped. Math: `$..$` uses the pandoc rule (closer not after a blank and not before a digit), so "costs $5 and $10" stays text; an unclosed delimiter is a literal character. Scripts: Unicode when every character has one, else `^x` or `^(xy)` (parentheses for more than one character, my choice, the spec only names the single character). Extras beyond the spec, all display-only: `\frac{a}{b}` -> "a/b" (parentheses for longer parts), `\sqrt{x}` -> "√x", function names (log, exp, ...), accents dropped (`\"o` -> o), `\\` -> blank. Everything else: command dropped, argument kept. The output never contains a backslash (final strip) so "no raw backslash command" holds by construction; a literal backslash in source text (e.g. a path) is therefore dropped too.
- Chat: `shown.md_text` = ids replaced, LaTeX cleaned, each piece through `escape_md`, then `*` / `**` added by code around the escaped text (blanks moved outside the markers); without emphasis it is exactly `escape_md` of the cleaned text. Used for quotes, overlap, difference, restated idea, hypothesis (card lead) and design text in `gate1_markdown` and `card_markdown`.
- Panel: `panel_model.rich` -> (plain text, spans) with the same character rules and cap as `panel_text` (`panel_text(plain) == plain`); the plain text stays in the old fields and the spans in new sibling fields (`QuoteItem.spans`, `EvidenceItem.overlap_spans` / `difference_spans`, `PlanSection.restated_spans`, `ExperimentSection.lead_spans`, `DesignItem.body_spans`), empty when nothing is emphasised, so existing props consumers and tests are unchanged. The JSX `Rich` renders each span as `<em>` / `<strong>` / `<span>` with the text as the only child (static test; S2 token scan unchanged and green).
- Not touched: the user's own idea text (panel "Your idea", chat "Idea:"), verdict label, finding messages, the writer report from core. Quote verification and the "verified" / "not found in source" flag come from `evidence_views` on the raw text (test pins that the raw quote still holds `\emph`).
- Changed assertions in items 2 and 3: none (no existing assertion pinned the raw wording; the old heading assertions never existed). New tests: tests/app/test_paper_labels.py, tests/app/test_display_text.py, one static JSX test.

## 2026-12-17 UI P2 item 2 review fixes (four items, one commit)
- Unclosed `\cite{`, `\ref{`, `\label{` (no closing brace within 300 characters): only the command token is dropped, the text stays (the `{` is then an ordinary group brace and disappears). Replaces "swallow the rest".
- Linear scan: unclosed `$`, `\(`, `\[` and `{` lookups are counted per text; after 100 failed lookups the rest is literal text (a "$ " x 25,000 input scans in well under a second; test < 1 s for 50k characters of each hostile filler).
- Id in parentheses: "(arxiv:...)" becomes "(Label)", not "((Label))" (one regex, whole-token rule unchanged).
- Paragraphs: `latex_segments` keeps line breaks as "\n"; `latex_plain` and the panel (`rich`, single-line React text) turn them into blanks as before. Chat `md_text` splits at blank lines, escapes each paragraph on its own (so none can start a heading or list) and joins with a blank line; a single line break is a blank. Note: `escape_md` itself flattens newlines, so the old chat text never had paragraphs either; this adds them. A multi-paragraph threat inside a "- " list item ends the item (later paragraphs are plain paragraphs).
- Literal backslash: a command name that is not followed by `{` or `[` and is not a known formatting switch (item, bfseries, ...) is kept as a word ("C:\Users\x" -> "C:Usersx"); only the backslash goes. Commands with an argument (`\unknowncmd{x}`) still drop the name.
- Changed assertion: test_paper_labels.py replace table "(arxiv:2508.21146)" now expects "(Ward et al. 2025)" (was "((Ward et al. 2025))"), as ordered.
- Follow-up (re-review): paragraph-preserving `md_text` is used ONLY for whole-block fields (card lead, rationale, expected outcome, falsified-if). `shown.md_inline` (always one line, line breaks are blanks) is used for list items (threats), quotes (`- verified: "..."` and `- ~~"..."~~ not found in source`), "Overlap:", "Difference:" and "**Restated:**", so a paragraph break can never split a list item or detach the strikethrough / "not found in source" flag from its quote (test renders it with markdown-it). `latex_plain` now collapses a line or paragraph break to one blank.

## 2026-12-17 UI P2 item 2: quote anchors and suffix scope (browser findings)
- Quote anchor: `Citations.anchor(passage_id)` = "Label, location" (location = the part after "#", cleaned of LaTeX and control characters, 40 characters at most); no "#" or empty location: just the label; unknown paper: the plain passage id. Panel: new `QuoteItem.source` (JSX shows it; the developer view shows the plain `passage_id`). Chat text copy: `(Label, location)`, developer view appends the plain id. The verified / not found flag logic is untouched.
- Suffix scope: the display set IS known where the views are built (the evidence of the gate view / card). `Citations.scoped(ids)` and `CitationStore.for_display(ids)` recompute the a/b suffixes only among those paper ids; the gate closures in planner_chat use it. SUPERSEDED by review: a paper that is only named inside displayed prose would share the label of a shown paper (misattribution), so the scope is the shown ids PLUS every paper whose id (or alt id) occurs as a whole token in the displayed texts (`Citations.referenced`, texts from `shown.gate1_texts` / `card_texts`). Colliding papers are all suffixed in paper-list order (deterministic); a lone shown paper with no collision gets no suffix. The developer anchor suffix now decides on `cite.known(paper id)` instead of comparing escaped strings.
- Changed assertions: none.

## 2026-12-17 UI P2 item 3: progress cards
- R6 feasibility (Chainlit 2.12.0, read from the frontend source map, no server): feasible. A step is open while `default_open` and collapses when it gets an `end` and `auto_collapse=True` (`Step.tsx` effect on `using`); `step.update()` replaces name, output and end of the same id and keeps child steps (`updateMessageById` merges); a message nested under a step is shown at the ROOT, so the text copy is a nested STEP (type tool, markdown output) inside the card, the gate message and the Diagrams message stay top-level below it. Reopened chats show completed cards collapsed (not running). Limit: Chainlit prefixes every step title with "Using"/"Used" (translation, `.chainlit/` untouchable), so a card reads "Used Plan ready".
- Pure model `progress_card.py` (titles, done lines, transitions); render `progress_cards.py` (`CardController` is both the sink's status layer and its milestone sender, so `ProgressSink` changed only by an optional `cards` argument that forwards counters). Done lines: a stage ends when its text before the colon changes; a repeated stage (each search round) is one line; "Applying your decision" and "Working on the run." are shown as "now" only. Titles: "Plan ready", "Literature search - R rounds - P papers" (no verdict), "Experiment design - critic N rounds" ("Experiment plan ready" without a count, "Literature search and experiment design - ..." when search and design share a stretch), "Report ready", "Stopped", "Timed out", "Something went wrong". Non-completed end: the open stage is "not finished", never "done".
- Question: developer view. Choice: unchanged (step rows and the Status row exactly as today, no cards). Reason: nesting the rows would move them off the top level that the tests pinning step rows assert; spec R2 allows "as today". Cards are the user view only.
- Question: milestones are no longer messages (they are lines inside the card), so the "Show panel" button no longer rides on them; it stays on the run-end and end-line messages. Between gates the user cannot re-open the panel from the chat. Open for the orchestrator.
- R5: running updates are coalesced (`CARD_MIN_GAP_S` = 1 s, delayed send carries the newest state, a close cancels it); every failure is logged and never reaches the run. A milestone after the run ended (verdict at the run end) falls back to a plain message.
- Changed assertions (user-view tests that pinned the replaced rows; the developer-view variants are unchanged): test_progress_order.py::test_user_view_has_no_step_rows_and_shows_milestones (rows are cards, text copies nested, milestones as card lines instead of messages), ::test_gate_message_is_the_last_row_below_the_waiting_status (user view: closed card instead of the Status row; developer branch unchanged), ::test_stop_and_timeout_end_with_the_fixed_line_not_finished (Status row asserts -> last card "Stopped"/"Timed out", never "Report ready"). tests/app/conftest.py: autouse fixture `no_card_gap` (like the panel one).

## 2026-12-17 UI P2 item 3: review fixes (orchestrator)
- Stopped, timed out and error cards are marked (`is_error`) again, as the old Status row was; the isError assertion is back in test_stop_and_timeout_end_with_the_fixed_line_not_finished. The milestone test pins the done lines of every card in order again.
- R4 "Show panel": checked Chainlit 2.12 composer commands. A command is a composer toggle that sends a user message with `command` set and needs typed text; it would enter `on_message` (rate limiter, idea routing) and the chat history, and its behaviour while a run's handler is still waiting at a gate is not verifiable offline. Not built (the idea text must reach the core untouched). Chosen: steps render their actions inside their body (`MessageButtons` in `Step.tsx`), so `cl.Action(...).send(for_id=card.id)` puts "Show panel" on the newest progress card (open while it runs); older cards lose it (`remove`), never on a gate prompt. Run-end and end-line messages still carry it. Limit: at a gate the card is collapsed, the button is inside it.
- Live title: "Searching literature - round 1 of 3" (no worker id in the user view; total from the seed `max_lit_rounds` or the core's `max_rounds` metadata; developer view unchanged). A failed first send resets the controller's layer so later updates never update() an unsent step.
- Changed assertions (my own new tests of the previous commit): test_progress_card.py running-view title/body (worker removed), end-title error flags (stopped/timeout True).
- Show panel limits seen in the browser: mid-run Chainlit disables every action (the card button is greyed while the task runs); at a gate the button sits inside the collapsed card and works after expanding it. At the run end the last card drops its button, so only the run-end message carries one.

## 2026-12-17 UI P2 item 2: Report tab
- `ReportSection(status, cost, note)` (panel_model, pure), `PanelView.report`, tab "report". Status is a fixed string per `StopReason` ("Status: completed", "stopped by you", "timeout ...", "error (the run failed)", "stopped (budget used up)", ...), never "Finished" for a non-completed run. Cost and calls come from `state["llm_calls"]` through `run_end.cost_values` (typed; the old `cost_line` uses the same helper); no cost line without calls or without a final state (run raised). Demo: " (recorded run)" after the cost. Note: "The full report is in the chat."
- Question: select the Report tab also for stopped / failed ends? Choice: yes, filled and selected at every run end (the honest status is the point there); gates keep their tabs.
- Question: the stop decision already shows the stop banner, the run end then needs one more update for the Report tab (final state is known only then). Choice: `stop(reason, report)` skips only when no report is passed. Cost of it: one extra panel update at a stopped end.
- Changed assertions: test_progress_order.py::test_stop_and_timeout_end... (banner count 1 -> 2, last view carries the report, the one before does not); ::test_panel_is_updated_only_at_start_gates_and_end (row 12 selected "experiment" -> "report", as the spec table says).

## 2026-12-17 UI P2 item 4: demo starters
- `app/starters.py` (pure) holds the two Chris strings (dev-01, dev-03, byte-identical, copied from the task) and `starters_for(replay_mode)` (both in "replay", none otherwise). `main.py` `@cl.set_starters` reads `llm.replay_mode` (typed, a ConfigError gives no starters). `cl.Starter(label, message)` only: no icon, no command, no external image (S2/S4).
- Labels (mine, no "novel"): "Membership inference on synthetic tabular data", "Suffix attack on an SAE safety monitor".
- A starter click is an ordinary user message, so it takes the normal `on_message` path (rate limit, `handle_idea`, `check_idea`); no new path. Tests compare against constants written out in the test file, check `on_message` hands the exact string to `handle_idea`, and that `check_idea` leaves both strings unchanged.
- K7 (starters and welcome message coexist): the welcome message code is untouched; not verifiable without a server.
- Changed assertions: none.

## 2026-12-17 UI P2 item 3: SVG diagrams in the Experiment tab
- Source: the typed `DiagramSpec` already holds fixed coordinates, so no layout is computed in JSX. New pure module `app/diagram_model.py` (`diagram_view`, `card_diagrams`) maps spec -> `DiagramView` (same nodes, edges, bands, tags, labels; extra drawing data only: text positions, tag box, arrowhead path, edge label anchor). Every string goes through `panel_text` (injected), caps 30 nodes / 60 edges / 10 bands / 10 labels / 6 lines per node; an edge to a dropped node is dropped and the fixed note "Diagram truncated: ..." shows. No field was missing in `DiagramSpec`, no stop rule.
- JSX: `Diagram` in Workspace.jsx, React elements svg/g/rect/text/line/path only. Arrowheads are computed `<path>` triangles (no marker, so no `url(...)`). Long text is squeezed with `textLength`. Colours: rp-svg classes with theme variables (`--background`, `--foreground`, `--border`, `--destructive`, `--muted-foreground`), no fixed hex; tag status is also in the tag text and in the stroke style (dashed/solid), not colour alone. Section "Diagrams" sits between the run grid and Parameters; threat-model wording is the spec's (unchanged); the "No threat-model sketch" line is the existing constant.
- AC12: the drawing keeps its native size (1152 px canvas, readable 12 px text) and scrolls inside `.rp-diagram` (`overflow: auto`, `max-width: 100%`); the panel root keeps `overflow-x: hidden`. Scaling down to the panel width was rejected: text would be about 5 px. Orchestrator browser check at 1280x800 still needed.
- Question: the chat Plotly "Diagrams" message. Choice: developer view only (user view drops it, the panel has the SVG). Reason: the developer view keeps everything as today; the user view must not show two copies.
- Changed assertion: test_progress_order.py::test_user_view_has_no_step_rows_and_shows_milestones: `texts.count("Diagrams") == 1` became `== 0` (user view). The gate-order test is unchanged and green (its `tail` logic handles both).
- S2 scan extended (new tests in test_panel_jsx_static.py): no foreignObject, `<use`, xlink, `url(`, `<image`, `<script`, `<animate`, `<style`, `javascript:`, `data:`, event-handler props, `style=`; only the six SVG elements; no `while`/`for`/`do` loops; CSS svg colours only via `var(--...)`. The scan on event handlers covers Workspace.jsx only (SpikePanel.jsx keeps its own onClick).

## 2026-12-17 UI P2 item 3: review fixes (layout, tests)
- Layout: sideways scrolling is gone. `diagram_model` lays the spec out again for the panel (view box 420 wide, one column top to bottom in spec order, nodes 330 wide, text 12 px wrapped in Python to at most 2 lines per source line and 6 per node, tags above their node, bands as frames with a header row, static labels wrapped to 3 lines at the bottom). Forward neighbours: straight arrow at the right of the column, label left of it in the gap below the source; every other edge (skip, backward, self) runs in a lane at x 352 to 400 into the right side of the target. The spec's own coordinates are no longer drawn (Plotly still uses them); node ids, lines, tags, edges (src, dst, label), band and label texts are unchanged (AC15 tests compare these, the coordinate comparison in my own new test was dropped). Edges are `<path>` now (no `<line>`). svg is `width="100%"` with a viewBox; `.rp-diagram` keeps `overflow: auto` as a safety net (the existing test forbids the literal `overflow-x: auto`, so the shorthand is used).
- Truncation note: one honest note covers both the caps and edges whose node is not shown ("some nodes or edges are not shown"); tested.
- Changed assertions: only my own new tests of the previous commit (coordinates, squeeze, `<line>`). test_progress_order.py gate-order test gains the developer assertion (Plotly "Diagrams" message present once in developer view, absent in user view).

## 2026-12-17 Starters option A: no welcome message in demo mode
- Question: Chainlit shows starters only on an empty chat; on_chat_start always sent WELCOME. Choice (Chris, option A): replay mode with a good recording and cached sources sends no chat-start message; everything else unchanged.
- `demo_mode.chat_start(replay_mode, sources_demo_mode, problem)` (pure) is the decision table: off = WELCOME; record = WELCOME + badge/mismatch; replay good = nothing; replay with mismatch or recording problem = WELCOME + notice + problem. `welcome()` just executes it; a ConfigError still sends WELCOME. Settings (Developer view) are still sent first.
- The "Recorded demo run" notice: `handle_idea` sends the badge message after the idea check at every run start, and the panel shows its "Demo run" badge; nothing relies on the welcome badge. No existing welcome assertion needed a change (the mismatch and recording-problem tests still send WELCOME).
- Hardening: `.rp-diagram` uses `overflow-x: hidden; overflow-y: auto`; the JSX static test now rejects `overflow: auto|scroll` shorthand on rp- rules, and its diagram-box test (which pinned `overflow: auto`) pins the two longhands (tightening).
