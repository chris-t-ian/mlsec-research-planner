# Spec: stream-d, UI redesign package P0: wording and transparency (2026-12-17)

Source: docs/proposals/2026-12-17-ui-redesign-spec.md (approved by Chris). Sections 7, 9 and 13
are copied below in full, plus the P0 row of section 10 and the acceptance criteria that apply.

## Chris's decisions (spec section 15)
- A1 to A3 confirmed: gate buttons stay in the chat; step rows hidden by default with a
  "Developer view" switch (switch and quiet layer come in P1); SVG diagrams in P2.
- Section 7 wording ACCEPTED as written. Test assertions on wording changed by section 7 may be
  updated; list EACH updated assertion (file::test, old -> new) in your report. Security and
  logic assertions are never loosened.
- Tests that pin step rows may set the developer flag in their fixture, no assertion changed
  (relevant in P1; in P0 step rows stay as they are).
- `.chainlit/config.toml` is already done on main (5f70503): name, description,
  default_sidebar_state. Do not touch it.
- For this task stream-d may edit `chainlit.md` (and public/ files already allowed). Everything
  else in section 13 stays untouched.

## P0 scope (row of section 10)
| Package | Content | Estimate |
| --- | --- | --- |
| P0 | section 7 in the existing chat UI: name, labels, titles, gate texts, grouped parameters in `card_markdown`, config keys, `chainlit.md` | 0.25 day |

Orchestrator rulings for P0 (log them in docs/decisions/stream-D.md):
- R1 There is no panel yet. Gate messages keep showing the full content in the chat as today
  (plan, verdict, card Markdown), with the new headings, labels and button texts. The
  sentences of section 7 that point to the panel ("It is shown in the panel on the right",
  "in the panel (tab Verdict)", "(tab Experiment)") are left out in P0 and arrive with P1.
  Example Gate 1 first pass: "Your research plan is ready. Start the search with this plan,
  refine your idea, or stop." Everything else of the gate texts as in section 7.
- R2 Developer view: add a `developer: bool = False` parameter to the model/Markdown builders
  where section 7 drops detail (pivot counters, experiment id, revision breadcrumb, check ids,
  field names, regex bounds). `developer=True` renders today's detail plus a "Technical details"
  block (experiment id, template key, revision, check row ids, field names, regex bounds).
  The call sites pass False in P0; P1 wires the chat-settings switch.
- R3 Milestones (section 7) are P1 (they depend on the quiet view); not in P0.
- R4 `chainlit.md`: title "MLsec Research Planner", the config description as lead, then the
  existing bullets updated to section 7 wording (verdict forms "already done", "partially
  done", "no prior work found among N papers judged"; "validated experiment plan"; "Nothing is
  executed"). Never "novel". Keep the untrusted-data sentence.
- R5 Add a wording-guard test: no fixed string in `app/` contains "novel" (case-insensitive,
  excluding the guard test itself and identifiers like test names if unavoidable; document how).
- Label maps (TOPIC_LABELS, PARAM_LABELS, attack/generator/dataset labels for the title) live in
  the pure model modules; unknown keys fall back as section 7 says. PARAM_NOTES and the
  threat-model sketch text are Chris-owned: unchanged.
- The idea text reaches the core unchanged; no change alters an LLM request.

## Acceptance (from spec section 11)
- AC1 Header and README text say "MLsec Research Planner"; the old name appears nowhere in `app/`, `.chainlit/config.toml`, `chainlit.md`.
- AC6 Parameters: two groups, plain labels, allowed range in words, "why" column filled where `PARAM_NOTES` has an entry, the explanatory sentence above the table. In the text copy (P0: the card Markdown).
- AC8 Gate actions, decisions, timeouts, error re-ask loops and input checks (`check_idea` on the refined idea and the feedback) behave as before; `Command(resume=None)` is never sent.
- AC13 Verdict wording: "novel" appears in no UI string.
- AC14 `uv run just test` green. Security and logic assertions are not loosened. Assertions on wording changed by section 7 may be updated; list each one in the report.
- Tests per section 12 that apply to P0: `test_gate1_model.py`, `test_card_model.py` (labels, title from typed values, parameter groups, range wording, unknown-field fallback, no regex in the user view); `test_safe_text.py` keeps covering the changed gate texts.

## Report (max 15 lines)
Commits, test count, every updated wording assertion (file::test, old -> new), decisions logged,
what Chris will see in the chat (3-5 lines), open questions.

## 7. Wording and transparency (package P0, independent of the panel)

All texts below are proposals; Chris confirms or edits them before merge. Verdict wording rules are unchanged: only "already done", "partially done", "no prior work found among N papers judged"; never "novel". "Validated experiment plan", never "experiment results".

User view (developer view keeps today's detail):

| Today | New |
| --- | --- |
| Header "ML Privacy & Security Research Assistant" | "MLsec Research Planner" |
| `Gate 1 · pivot 0 · pivots left 2` | removed; where relevant: "You can refine the idea 2 more times after a verdict." |
| `Topic: membership_inference` | "Topic: Membership inference" (`TOPIC_LABELS`, fallback: underscores to spaces, first letter upper case) |
| `q1`, `q2`, `q3` | "Question 1", "Question 2", "Question 3" |
| Card title = `experiment_id` | For `mia_gen_lra`: "Gen-LRA membership inference on TVAE synthetic data (Adult)", built from the typed fields attack, generator, dataset through label maps. Stub templates: template label. Prose-only: unchanged |
| `mia_gen_lra · revision 0 · Gate 2` | "Experiment plan"; "Revision 1 of 2" only when revision > 0 |
| Buttons Gate 1 "Continue" | first pass "Start the search"; after already done "Design anyway". Contract action stays `continue` |
| Check ids (C1, T1) in user text | plain check label; ids only in developer view and in "Technical details" |

Gate messages (chat):
- Gate 1, first pass: "Your research plan is ready. It is shown in the panel on the right. Start the search with this plan, refine your idea, or stop."
- Gate 1 after already done: "Verdict: Already done. The closest work and the quotes are in the panel (tab Verdict). You can design the experiment anyway as a replication, refine your idea (N left), or stop." With no refinements left: "Refining is no longer available."
- Gate 2: "The experiment plan is ready for your review (tab Experiment): P checks passed, W warnings, B blockers. Nothing was executed. You can send it back to the designer N more time(s)."
- `request.error` is shown above the message as today (escaped).

Milestones (chat, one line each): "Plan approved. Searching the literature." / "Idea refined. Planning again." / "Search finished: R rounds, P papers." / "Verdict: <head>." (sent when the verdict is final: at Gate 1 with a verdict, when the designer starts, or at run end, whichever comes first) / "You chose: design anyway." / "Sent back to the designer (revision n of 2)." / "Experiment plan approved."

Parameters (the transparency fix). One sentence above the table: "The designer model proposes the values. Code checks every value against the allowed range of the template before you see it; values outside the range are rejected."

| Group | Fields | Columns |
| --- | --- | --- |
| Chosen by the designer | all config fields not in `FIXED_FIELDS`, except `experiment_id` and `hypothesis` | Parameter (label), Value, Allowed range, Why this range, Check |
| Fixed by the template | `FIXED_FIELDS` | Parameter, Value |
| Technical details (developer view) | `experiment_id`, field names, regex bounds, check row ids | as today |

- Rows still come from iterating `model_fields` (no hand-written row list). `ParamRow` gains `label` and `group`.
- `PARAM_LABELS` proposal for `mia_gen_lra`: generator "Generator model", generator_epochs "Generator training epochs", n_members "Training records |T|", n_synthetic "Synthetic records |S|", n_reference "Reference records |R|", n_target_members "Evaluated members", n_target_nonmembers "Evaluated non-members", k "Gen-LRA neighbourhood size k", baselines "Baseline attacks", metrics "Primary metrics", secondary_metrics "Secondary metrics", seeds "Random seeds", template "Template", dataset "Dataset", attack "Attack". Unknown field: field name with underscores replaced.
- Allowed range in words from the schema: "10 to 2,000", "one of: tvae, ctgan", "at least 3 values". A regex pattern is never shown in the user view.
- "Why this range" = existing `PARAM_NOTES` (Chris-owned, unchanged). The compute row and the hypothesis stay as they are (hypothesis is the lead, not a parameter).

## 9. Security of the new rendering path

Unchanged: all chat messages, text copies and step rows keep the existing Markdown renderers, `escape_md` and `sanitize_text`; `unsafe_allow_html = false`; no `custom_js`.

New rules for the panel:
- S1 Props are data only, built in `panel_model.py` from typed view models. Every free-text string passes `panel_text()`: removes control characters, bidi overrides and zero-width characters, caps the length per field, adds no Markdown escaping (React shows text literally).
- S2 The JSX file renders strings only as React text children. Forbidden tokens in the file (static test): `dangerouslySetInnerHTML`, `innerHTML`, `<a`, `href`, `src=`, `<img`, `<iframe`, `window.open`, `eval`, `Function(`, `fetch(`, `XMLHttpRequest`, `localStorage`, `@/components/markdown`, `@/components/renderer`, `sendUserMessage`, `updateElement`, `deleteElement`, `callAction`.
- S3 Nothing in the panel is clickable as a link. Paper ids and URL-like text are plain text.
- S4 Banner and error texts are fixed strings selected by status. Exception text never enters props. `request.error` passes `panel_text()`.
- S5 Diagrams take only `DiagramSpec` values (typed config values and static wording).
- S6 Caps: at most 10 evidence entries and 5 quotes each in the panel, total props under 200 KB; beyond that a fixed "more in the report" marker.
- S7 Verdict head only from `NoveltyAssessment.label` or the existing `_verdict_of` logic. The word "novel" appears in no fixed string of `app/` or the JSX file.

## 13. Do not touch

- `src/` completely: core, `contracts.py`, `events.py`, prompts, `report_markdown.py`.
- `config/`, `configs/`, `scripts/`, `benchmarks/`, `eval/`, `data/` (including `data/cache/llm_replay.sqlite3`), `runs/`, `.env`.
- `docs/handoff.md`, `docs/critic-checks.md`, `docs/autonomy.md`, `CLAUDE.md`.
- `.chainlit/config.toml` except the three keys in section 6. `public/theme.json`.
- `pyproject.toml` and `uv.lock`: no new dependency, no Node toolchain.
- Chris-owned wording: threat-model sketch text, `PARAM_NOTES`, verdict forms.
- No paid calls. No change that alters an LLM request.

