# Spec (draft): Stream D, Experiment Card at Gate 2

Status: draft by the chat, 2026-12-12. Not yet reviewed by Chris. Written against main at 3270519 (contracts v1.0.5, `docs/critic-checks.md` as of that commit). Mockup: Design canvas "Experiment Card: Gen-LRA Mockup" https://claude.ai/artifact/HGD5EPwtWobcfgD9CwfHd9. Where the mockup and this spec differ, this spec wins (section 2 lists the differences).

Context: the hand-written MIA core is dropped for the submission (time). The agent's design output is a validated experiment plan, shown as a card. The card is rendered deterministically from `Gate2Request`; no LLM draws or lays out anything.

## 1. Goal

Render one `Gate2Request` (`assessment`, `design`, `critic`, `revisions_left`, `error`) as an Experiment Card with five blocks: header, pipeline diagram with critic tags, threat-model sketch, parameter table, design text and evidence. Plus the Gate 2 actions.

Out of scope: Gate 1 UI, progress events, the Markdown writer (`agent/planner/report_markdown.py`), diagrams for stub templates, any contract change.

## 2. Where the mockup is wrong (checked against contracts.py)

| Mockup | Contract reality | Spec decision |
| --- | --- | --- |
| "9 checks passed" | `CriticReport.findings` holds only failures; nothing records which checks ran | Status per `CheckName` is derived (section 4). No contract change |
| Tags "n in 250..40,000", "1,000 x 0.01 >= 10" as critic checks | These are schema validators (`MIAGenLRAConfig` bounds, `_sample_sizes`). A config that exists has passed them | Not shown as tags. Bounds appear in the parameter table |
| Provenance column: each parameter linked to a verified quote | No per-parameter source exists. Verified quotes belong to `assessment.judgement.closest_work`, not to config fields | Column becomes "Bound rationale" (static, per template, section 6). Verified quotes get their own evidence block |
| Node "Split 80 / 10 / 10" | The config has no split field, only `n_members`, `n_reference`, `n_target_members`, `n_target_nonmembers` | Node becomes "Sample T, R, H" with these numbers |
| Card title | No title field | Title = `config.experiment_id`, lead text = `config.hypothesis` |
| Two buttons | `Gate2Decision.action` is `approve` / `revise` / `stop`; `revise` needs `feedback` | Three actions (section 8) |
| No design text | `DesignOut` has `rationale`, `expected_outcome`, `falsified_if`, `threats_to_validity` | Added as block 5; O1 to O3 findings attach there |
| Baseline "DCR" | `baselines` is a list (`dcr`, `dcr_diff`, `domias`) | Show the list |

## 3. Architecture

Three layers, so the logic is testable without Chainlit:

1. `app/card_model.py` (pure, no `chainlit` or `plotly` import): `build_card(request: Gate2Request) -> ExperimentCard`. Frozen Pydantic view model. All derivation rules of sections 4 to 7 live here.
2. `app/card_diagram.py` (pure): `pipeline_spec(card) -> DiagramSpec | None` and `threat_spec(card) -> DiagramSpec | None`. A `DiagramSpec` is nodes (id, x, y, w, h, lines of text, tag), edges (from, to, label) and bands, with fixed coordinates per template.
3. `app/render.py`: turns `ExperimentCard` and `DiagramSpec` into Chainlit elements.

Rendering backend (open decision D2): default is a Plotly figure built from `DiagramSpec` (shapes and annotations), because `cl.Plotly` already works in this app (`rag_elements`, render.py). Alternative: `cl.CustomElement` with SVG. The `DiagramSpec` layer makes the backend swappable; do not start with the alternative without a 30 minute spike.

Hard rule: diagrams contain only typed values from the validated config (ints, Literal values, `experiment_id`). No free LLM text ever enters a diagram. Free text (hypothesis, rationale, finding messages, O3 claims) is shown only in Markdown blocks and passes through `escape_md` (`agent/planner/report_markdown.py`).

## 4. Check status (derived, no contract change)

One status per `CheckName`, computed from `critic.findings` and `critic.overclaim_status`:

- `blocker`: any finding of that check with severity `blocker`.
- `warning`: otherwise, any finding with severity `warning`.
- `not_applicable`: the check has no row for this template (table below), or `design.config is None` for baseline / seeds / sample_size / budget.
- `pass`: applicable and no finding.
- `overclaiming` is split in two lines: deterministic part (O1, O2) as above; LLM part (O3) is `pass` only when `overclaim_status == "ok"` and no finding with origin `llm`; for `failed`, `skipped_budget`, `disabled` show "not run: <status>". Never show O3 as passed when it did not run.

Applicability (from `docs/critic-checks.md`; pin it with a test that fails when the doc gains a row):

| CheckName | mia_gen_lra | sae_feature_suppression | backdoor_poisoning | prose-only |
| --- | --- | --- | --- | --- |
| quote_match | yes | yes | yes | yes |
| baseline | B1, B2 | B3 | n/a | n/a |
| seeds | S1 | S1 | S1 | n/a |
| sample_size | N2, N3 | N4, N5 | n/a | n/a |
| budget | C1 to C3 | C1 to C3 | C1 to C3 | n/a |
| template_runnable | T1 | T1 | T1 | T2 |
| overclaiming | O1 to O3 | O1 to O3 | O1 to O3 | O1 to O3 |

Header counts: "n passed", "n warnings", "n blockers" count findings for warnings and blockers, and `pass` statuses for passed. `not_applicable` and "not run" are listed, never counted as passed.

Row ids: every deterministic finding message starts with its row id ("B1: ..."), per the critic spec. Extract with `^([A-Z]\d):`. No match: the finding is shown in the card-level list only, never dropped.

## 5. Header

| Element | Source |
| --- | --- |
| Breadcrumb | `design.template` (or "prose-only"), `design.revision`, "Gate 2" |
| Title | `design.config.experiment_id`; prose-only: "Experiment design (no template)" |
| Lead text | `design.config.hypothesis` (escaped) |
| Verdict line | `assessment.label` (property; already contains sources and UNVERIFIED) |
| "Design anyway" note | shown iff `assessment.judgement.verdict == already_done` (reaching Gate 2 then implies Gate 1 `continue`) |
| Quote blockers | Q1 to Q3 findings (target `assessment`), directly under the verdict |
| Counts | section 4 |
| Run grid | `len(config.seeds)` seeds x 1 generator = `len(config.seeds)` runs |
| Execution banner | `type(config).RUNNABLE` False: "Plan only. Template is not runnable, nothing was executed." True: "Not executed. No results." Prose-only: "Prose design only." |
| Error banner | `request.error` (escaped), above everything |

## 6. Pipeline diagram and parameter table (mia_gen_lra only in v1)

Canvas 1152 x 352, nodes 192 x 88, coordinates as in the mockup.

| Node id | x, y | Lines | Fields | Tag from |
| --- | --- | --- | --- | --- |
| dataset | 0, 40 | "Adult", "48,842 records" | `dataset`; constant `ADULT_N_RECORDS` (contracts docstring) | none |
| sample | 240, 40 | "Sample T, R, H", "T = n, R = n" | `n_members`, `n_reference` | none |
| fit | 480, 40 | "Fit <generator> on T", "<n> epochs" | `generator`, `generator_epochs` | budget (C1 to C3) |
| synthetic | 720, 40 | "Synthetic S", "S = n" | `n_synthetic` | sample_size row N3 |
| eval | 240, 224 | "Eval set", "n members, n non-members" | `n_target_members`, `n_target_nonmembers` | sample_size row N2 |
| attack | 720, 224 | "Gen-LRA, k = n", "baselines: ..." | `k`, `baselines` | baseline (B1, B2) |
| metrics | 960, 224 | metrics; secondary metrics marked "secondary" | `metrics`, `secondary_metrics` | none |
| run grid (label) | 960, 52 | section 5 | `seeds` | seeds (S1) |

Edges: dataset to sample; sample to fit; fit to synthetic; sample to eval ("T and H"); synthetic to attack ("synthetic data only"); eval to attack ("targets + R"); attack to metrics.

Tag text: status word plus row id or check name ("warn · N3", "pass · baseline"). Status is always written as a word, colour is secondary. Node tag = worst status among its mapped rows.

Parameter table, one row per config field, generated by iterating `type(config).model_fields` (no hand-written row list):

| Column | Source |
| --- | --- |
| Parameter | field name |
| Value | field value |
| Schema bound | derived from field metadata (`ge` / `le`, Literal options, list `min_length`) |
| Set by | "code" if the field is in `FIXED_FIELDS`, else "designer (LLM), schema-validated" |
| Bound rationale | static dict `PARAM_NOTES[template][field]`, Chris-owned text; missing entry shows an empty cell |
| Check | status of the mapped check, or empty |

Plus one compute row: `design.estimate is None` shows "not estimated" (C1 fires anyway); non-runnable templates show "not estimated" plus `estimate.basis`, never "0 h"; otherwise `cpu_hours`, `runnable_locally`, `basis`, `warnings`.

Stub templates in v1: no pipeline diagram, table and T1 notice only. Prose-only: no diagram and no table, T2 notice plus block 5.

## 7. Threat model, design text, evidence

Threat-model sketch: static per template, `THREAT_MODELS[template]`, no dynamic values. v1 has one entry (mia_gen_lra), layout as in the mockup: band "Data holder" with Training data T and Generator; band "Attacker, no-box: sees S and R only" with Synthetic S, Reference R, Membership score; one edge "released" crossing the bands; text line "Not accessible to the attacker: training records, model weights, queries to the generator." The content is Chris-owned (it states the threat model); the stream implements the layout and takes the wording from this spec unchanged. Other templates: no sketch, one line "No threat-model sketch for this template."

Design text (block 5): `design.design.rationale`, `expected_outcome`, `falsified_if`, `threats_to_validity`, all escaped. O1 / O2 findings are shown at the field named in `finding.ref`; O3 findings as a list with claim, problem, suggested rewrite.

Evidence: for each `assessment.judgement.closest_work` entry: paper id, `overlap`, `difference`, quotes. A quote is marked "verified" iff it is not in `assessment.failed_quotes`; failed quotes are shown struck through with "not found in source". This block is evidence for the verdict, not for the parameters; say so in its caption.

## 8. Gate 2 actions

- Approve: `Gate2Decision(action="approve")`.
- Send back to designer: `action="revise"` with required feedback text; disabled when `revisions_left == 0`; show "Revisions left: n".
- Stop: `action="stop"`.
- Never resume with `None` (LangGraph 1.2.24 crashes). An invalid resume re-interrupts with `request.error`; show it and keep the card.

## 9. Acceptance

- Fixture `Gate2Request` built from `configs/examples/mia_tvae_cpu.yaml`: every number in `DiagramSpec` and in the table equals the config field (parametrised over fields).
- Status derivation: one test per row of the section 4 table, including `overclaim_status` in all four values and a finding without row id.
- Cases: prose-only design; stub template; `estimate is None`; `request.error` set; already_done verdict; UNVERIFIED assessment.
- Determinism: the same request gives byte-identical `DiagramSpec` and figure JSON.
- Injection: a hypothesis and an O3 claim containing Markdown, HTML and a `<script>` tag render as literal text; no free text appears in any `DiagramSpec`.
- Layout: no two node boxes overlap; every edge endpoint lies on a node border.
- `app/card_model.py` and `app/card_diagram.py` import neither `chainlit` nor `plotly`.
- `uv run just test` green, offline.

## 10. Do not touch

`contracts.py`, `agent/`, `experiments/`, `tools/sources/`, prompts, `config/settings.yaml`, `docs/critic-checks.md`. Stop and report if the card needs a field that the contract does not have.

## 11. Open decisions for Chris

- D1 (contract, v1.0.6): with the MIA core dropped, `MIAGenLRAConfig.RUNNABLE = True` and its docstring "Implemented and tested" are wrong. Setting it to False makes T1 fire on every MIA card (honest) and touches `tests/experiments/test_example_configs.py`, the loader and the runner tests. Alternative: keep True and finish the core after the submission, but then the card banner says "Not executed" instead of "Plan only".
- D2: rendering backend, Plotly (default) or CustomElement with SVG.
- D3: `PARAM_NOTES` wording for mia_gen_lra. Proposal: take the per-field comments in `MIAGenLRAConfig` (for example `k`: "Gen-LRA neighbourhood size; paper default 10, Ward et al. 2025, arXiv:2508.21146").
- D4: threat-model wording in section 7.
- D5: passed-check display relies on the applicability table. The clean alternative is a `checks_run` field on `CriticReport`; not recommended before the submission.
- D6: handoff section 2 and the walkthrough script need the new wording ("validated experiment plan", runner as future work).
