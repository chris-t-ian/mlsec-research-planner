"""View model of the research workspace panel (pure: no chainlit, no plotly).

``PanelView`` is a frozen Pydantic model built only from typed view models (``Gate1View``,
``ExperimentCard``) and fixed strings. ``to_props()`` gives the JSON-safe props of the
``Workspace`` element (``"v": 1``). Rules (spec section 9):

- S1 every free-text string passes ``panel_text``: control, bidi and zero-width characters are
  removed and the length is capped per field. No Markdown escaping: React shows text literally.
- S4 banners are fixed strings selected by a state or a stop reason; exception text never
  enters a view. ``request.error`` passes ``panel_text``.
- S6 at most 10 evidence entries and 5 quotes each, props below 200 KB; beyond that a fixed
  "more in the report" marker.
- S7 the verdict head is ``NoveltyAssessment.label`` (via the Gate 1 view / the card).

The panel is updated only at run start, at the gates and at the run end (a new element key
remounts it), so a view is a snapshot: the builders return a new view and never mutate.
"""

from __future__ import annotations

import json
import unicodedata
from enum import StrEnum
from typing import Any, Literal

from card_markdown import _DESIGN_FIELDS, _ID_PREFIX, PARAM_INTRO, compute_value
from card_model import (
    STATUS_WORD,
    ExperimentCard,
    FindingView,
    check_label,
    plural,
    times,
    topic_label,
)
from citations import Citations
from demo_mode import REPLAY_MISS_LINE
from diagram_model import DiagramView, card_diagrams
from display_text import cap_segments, latex_segments
from gate1_model import Gate1View, question_label, strip_sources
from phase_model import PhaseItem
from pydantic import BaseModel, ConfigDict
from run_end import RUN_FAILED, SETUP_ERROR, STATUS_LINES, TIMEOUT_STOP_LINE, cost_values
from shown import prose

from mlsec_planner.contracts import NoveltyAssessment, RunStatus

PANEL_VERSION = 1
MAX_PROPS_BYTES = 200_000
MAX_EVIDENCE = 10
MAX_QUOTES = 5
MAX_FINDINGS = 30

# caps per field (characters)
CAP_IDEA = 1000
CAP_TEXT = 800
CAP_SHORT = 200
CAP_ID = 200
CAP_QUOTE = 400
CAP_ERROR = 500

BANNER_PLANNING = "Planning the research"
BANNER_WAITING = "Waiting for your decision"
BANNER_FINISHED = "Finished"
# after a gate decision (section 8 rows 5 and 11): fixed strings, one update right after the answer
BANNER_SEARCHING = "Searching the literature"
BANNER_DESIGNING = "Designing the experiment"
BANNER_REPLANNING = "Planning again"
BANNER_REVISING = "Revision in progress. This is the previous version."
BANNER_WRITING = "Writing the report"
MORE_IN_REPORT = "More entries are in the report."
REFINE_NOTE = "You can refine the idea {times} after a verdict."
DESIGN_ANYWAY_NOTE = (
    "Design anyway: the verdict is already done; you chose to design it as a replication."
)

VERDICT_HELP = {
    "already_done": (
        "Prior work already covers the main claim. You can still design the experiment "
        "as a replication."
    ),
    "partially_done": "Prior work covers part of the idea. What it leaves open is listed below.",
    "no_prior_work_found": (
        "No closest work was found among the papers judged. This does not prove that "
        "nothing exists."
    ),
}

State = Literal["running", "waiting", "done", "stopped"]
Tab = Literal["plan", "verdict", "experiment", "report"]


class StopReason(StrEnum):
    """Why a run ended without a report; each maps to the same fixed line the chat shows."""

    USER = "user"
    TIMEOUT = "timeout"
    BUDGET = "budget"
    FAILED = "failed"  # the final state says failed
    ERROR = "error"  # the run raised
    REPLAY_MISS = "replay_miss"
    SETUP = "setup"
    ENDED = "ended"  # the run ended without a final status


STOP_LINES: dict[StopReason, str] = {
    StopReason.USER: STATUS_LINES[RunStatus.STOPPED_BY_USER],
    StopReason.TIMEOUT: TIMEOUT_STOP_LINE,
    StopReason.BUDGET: STATUS_LINES[RunStatus.BUDGET_EXHAUSTED],
    StopReason.FAILED: STATUS_LINES[RunStatus.FAILED],
    StopReason.ERROR: RUN_FAILED,
    StopReason.REPLAY_MISS: REPLAY_MISS_LINE,
    StopReason.SETUP: SETUP_ERROR,
    StopReason.ENDED: STATUS_LINES[RunStatus.RUNNING],
}


def stop_reason_for(
    status: Any, completed: bool, timed_out: bool, replay_miss: bool
) -> StopReason | None:
    """The reason of an ended run that has no report, same choice as ``run_end_markdown``;
    None for a completed run."""
    if completed:
        return None
    if status == RunStatus.STOPPED_BY_USER:
        return StopReason.TIMEOUT if timed_out else StopReason.USER
    if status == RunStatus.BUDGET_EXHAUSTED:
        return StopReason.BUDGET
    if status == RunStatus.FAILED:
        return StopReason.REPLAY_MISS if replay_miss else StopReason.FAILED
    return StopReason.ENDED


REPORT_COMPLETED = "Status: completed"
REPORT_STATUS: dict[StopReason, str] = {
    StopReason.USER: "Status: stopped by you",
    StopReason.TIMEOUT: "Status: timeout (no answer arrived in time)",
    StopReason.BUDGET: "Status: stopped (budget used up)",
    StopReason.FAILED: "Status: error (the run failed)",
    StopReason.ERROR: "Status: error (the run failed)",
    StopReason.REPLAY_MISS: "Status: stopped (step not recorded for demo mode)",
    StopReason.SETUP: "Status: error (setup failed)",
    StopReason.ENDED: "Status: ended without a final status",
}
REPORT_IN_CHAT = "The full report is in the chat."
RECORDED_RUN = "(recorded run)"


# --------------------------------------------------------------------------- panel_text


def _scrub(text: str) -> str:
    """The character part of ``panel_text`` (no strip, no cap)."""
    out: list[str] = []
    for ch in text:
        cat = unicodedata.category(ch)
        if ch in "\t\n\r" or cat in ("Zl", "Zp"):
            out.append(" ")
        elif cat in ("Cc", "Cf", "Cs"):
            continue
        else:
            out.append(ch)
    return "".join(out)


def panel_text(text: Any, limit: int = CAP_TEXT) -> str:
    """Free text made safe for a React text child: control characters (Cc), format characters
    (Cf: bidi overrides, zero-width, BOM) and lone surrogates are removed; tabs and line breaks
    become spaces; the length is capped. No escaping is added."""
    if not isinstance(text, str) or limit <= 0:
        return ""
    cleaned = _scrub(text).strip()
    if len(cleaned) > limit:
        return cleaned[: max(limit - 1, 0)].rstrip() + "…"
    return cleaned


class Span(BaseModel):
    """One styled piece of a rich text: ``s`` is "" (plain), "i" (italic) or "b" (bold). Rendered
    by the JSX as a React text child inside em / strong, never as HTML."""

    model_config = ConfigDict(frozen=True)
    t: str
    s: str = ""


def rich(
    text: Any, limit: int = CAP_TEXT, cite: Citations | None = None
) -> tuple[str, tuple[Span, ...]]:
    """Free prose as (plain text, spans): ids replaced by "(Label)", LaTeX cleaned, then every
    piece made safe like ``panel_text`` (same characters removed, same cap). ``spans`` is empty
    when nothing is emphasised; otherwise their texts joined equal the plain text."""
    if not isinstance(text, str) or limit <= 0:
        return "", ()
    parts = [(style, _scrub(t)) for style, t in latex_segments(prose(text, cite))]
    parts = [(style, t) for style, t in parts if t]
    if parts:
        parts[0] = (parts[0][0], parts[0][1].lstrip())
        parts[-1] = (parts[-1][0], parts[-1][1].rstrip())
    parts = [(style, t) for style, t in parts if t]
    merged: list[tuple[str, str]] = []
    for style, t in cap_segments(parts, limit):
        if merged and merged[-1][0] == style:
            merged[-1] = (style, merged[-1][1] + t)
        elif t:
            merged.append((style, t))
    plain = "".join(t for _, t in merged)
    spans = tuple(Span(t=t, s=style) for style, t in merged) if any(s for s, _ in merged) else ()
    return plain, spans


def _t(text: Any, limit: int = CAP_TEXT) -> str:
    return panel_text(text, limit)


def _opt(text: Any, limit: int = CAP_TEXT) -> str | None:
    shown = panel_text(text, limit)
    return shown or None


# --------------------------------------------------------------------------- sections


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class QuestionItem(_Frozen):
    label: str
    question: str
    queries: tuple[str, ...]
    why: str


class PlanSection(_Frozen):
    idea: str
    restated: str | None = None
    restated_spans: tuple[Span, ...] = ()
    topic: str | None = None
    key_terms: tuple[str, ...] = ()
    questions: tuple[QuestionItem, ...] = ()
    assumptions: tuple[str, ...] = ()
    avoided: tuple[str, ...] = ()
    refine_note: str | None = None


class QuoteItem(_Frozen):
    passage_id: str  # the plain id: shown only in the developer view
    source: str = ""  # "Ward et al. 2025, abstract": the anchor of the quote
    text: str
    verified: bool
    spans: tuple[Span, ...] = ()


class EvidenceItem(_Frozen):
    paper_id: str  # the plain id: shown only in the developer view
    label: str = ""  # author-year citation ("Ward et al. 2025"), the heading
    overlap: str
    difference: str
    quotes: tuple[QuoteItem, ...]
    overlap_spans: tuple[Span, ...] = ()
    difference_spans: tuple[Span, ...] = ()


class VerdictSection(_Frozen):
    head: str  # NoveltyAssessment.label
    confidence: str | None
    help: str | None
    evidence: tuple[EvidenceItem, ...] = ()
    no_evidence: bool = False
    more: str | None = None


class FindingItem(_Frozen):
    severity: str
    check: str
    message: str


class CheckItem(_Frozen):
    label: str
    status: str


class ParamItem(_Frozen):
    label: str
    value: str
    range: str = ""
    why: str = ""
    check: str = ""


class DesignItem(_Frozen):
    title: str
    body: tuple[str, ...]
    body_spans: tuple[tuple[Span, ...], ...] = ()  # parallel to body; () entries: no emphasis
    findings: tuple[FindingItem, ...] = ()


class TechnicalSection(_Frozen):
    experiment_id: str | None
    template: str
    revision: int
    check_rows: tuple[str, ...]
    fields: tuple[ParamItem, ...]  # label = field name, value, range = schema bound, why = set by


class ExperimentSection(_Frozen):
    breadcrumb: str
    title: str
    lead: str | None
    lead_spans: tuple[Span, ...] = ()
    banner: str
    verdict_line: str
    design_note: str | None
    passed: int
    warnings: int
    blockers: int
    count_labels: tuple[str, str, str]  # "2 passed", "1 warning", "0 blockers"
    run_grid: str | None
    diagrams: tuple[DiagramView, ...] = ()
    diagram_note: str | None = None
    quote_blockers: tuple[FindingItem, ...]
    checks: tuple[CheckItem, ...]
    findings: tuple[FindingItem, ...]
    params_intro: str | None
    designer_params: tuple[ParamItem, ...]
    fixed_params: tuple[ParamItem, ...]
    compute: str | None
    template_notice: str | None
    design: tuple[DesignItem, ...]
    technical: TechnicalSection | None
    more: str | None = None


class ReportSection(_Frozen):
    """Report tab: fixed status line, cost from typed values of the final state, one fixed
    line. No free text, nothing parsed from the report Markdown."""

    status: str
    cost: str | None = None
    note: str = REPORT_IN_CHAT


class PanelView(_Frozen):
    demo: bool = False
    state: State = "running"
    banner: str = BANNER_PLANNING
    selected: Tab = "plan"
    developer: bool = False  # the developer view also shows plain paper ids
    rev: int = 0
    select_rev: int = 0  # rev of the last change of an artefact or of the selected tab
    phases: tuple[PhaseItem, ...] = ()  # the live stepper (phase_model)
    error: str | None = None
    plan: PlanSection | None = None
    verdict: VerdictSection | None = None
    experiment: ExperimentSection | None = None
    report: ReportSection | None = None

    def to_props(self) -> dict[str, Any]:
        """JSON-safe props; ``"v": 1``; below ``MAX_PROPS_BYTES`` (see ``_fit``)."""
        return _fit(self)


# --------------------------------------------------------------------------- props size


def _props(view: PanelView) -> dict[str, Any]:
    return {"v": PANEL_VERSION, **view.model_dump(mode="json")}


def _size(props: dict[str, Any]) -> int:
    return len(json.dumps(props, ensure_ascii=False).encode("utf-8"))


def _without_evidence(view: PanelView) -> PanelView:
    if view.verdict is None:
        return view
    return view.model_copy(
        update={"verdict": view.verdict.model_copy(update={"evidence": (), "more": MORE_IN_REPORT})}
    )


def _without_findings(view: PanelView) -> PanelView:
    exp = view.experiment
    if exp is None:
        return view
    design = tuple(d.model_copy(update={"findings": ()}) for d in exp.design)
    return view.model_copy(
        update={
            "experiment": exp.model_copy(
                update={"findings": (), "design": design, "more": MORE_IN_REPORT}
            )
        }
    )


def _without_experiment_detail(view: PanelView) -> PanelView:
    exp = view.experiment
    if exp is None:
        return view
    return view.model_copy(
        update={
            "experiment": exp.model_copy(
                update={
                    "designer_params": (),
                    "fixed_params": (),
                    "design": (),
                    "technical": None,
                    "more": MORE_IN_REPORT,
                }
            )
        }
    )


def _minimal(view: PanelView) -> PanelView:
    return PanelView(
        demo=view.demo,
        state=view.state,
        banner=view.banner,
        selected="plan",
        developer=view.developer,
        rev=view.rev,
        select_rev=view.select_rev,
        phases=view.phases,
        plan=PlanSection(idea=view.plan.idea) if view.plan is not None else None,
        report=view.report,
    )


def _fit(view: PanelView) -> dict[str, Any]:
    """Props under the size cap: drop the bulkiest parts in a fixed order, never raise."""
    props = _props(view)
    for reduce in (_without_evidence, _without_findings, _without_experiment_detail, _minimal):
        if _size(props) <= MAX_PROPS_BYTES:
            return props
        view = reduce(view)
        props = _props(view)
    return props


# --------------------------------------------------------------------------- builders


def verdict_kind(label: str) -> str | None:
    """Verdict type from the fixed forms of ``NoveltyAssessment.label``."""
    if label.startswith("No prior work found"):
        return "no_prior_work_found"
    if label.startswith("Already done"):
        return "already_done"
    if label.startswith("Partially done"):
        return "partially_done"
    return None


def _quote(q: Any, cite: Citations | None = None) -> QuoteItem:
    text, spans = rich(q.text, CAP_QUOTE)  # a quote is cleaned of LaTeX, never relabelled
    return QuoteItem(
        passage_id=_t(q.passage_id, CAP_ID),
        source=_t(cite.anchor(q.passage_id) if cite else q.passage_id, CAP_SHORT),
        text=text,
        verified=q.verified,
        spans=spans,
    )


def _evidence(
    evidence: Any, cite: Citations | None = None
) -> tuple[tuple[EvidenceItem, ...], str | None]:
    items = []
    for e in list(evidence)[:MAX_EVIDENCE]:
        overlap, overlap_spans = rich(e.overlap, CAP_QUOTE, cite)
        difference, difference_spans = rich(e.difference, CAP_QUOTE, cite)
        items.append(
            EvidenceItem(
                paper_id=_t(e.paper_id, CAP_ID),
                label=_t(cite.label(e.paper_id) if cite else e.paper_id, CAP_SHORT),
                overlap=overlap,
                difference=difference,
                quotes=tuple(_quote(q, cite) for q in e.quotes[:MAX_QUOTES]),
                overlap_spans=overlap_spans,
                difference_spans=difference_spans,
            )
        )
    cut = len(evidence) > MAX_EVIDENCE or any(len(e.quotes) > MAX_QUOTES for e in evidence)
    return tuple(items), (MORE_IN_REPORT if cut else None)


def verdict_section(
    label: str, confidence: str | None, evidence: Any, cite: Citations | None = None
) -> VerdictSection:
    items, more = _evidence(evidence, cite)
    kind = verdict_kind(label)
    return VerdictSection(
        head=_t(strip_sources(label), CAP_TEXT),
        confidence=_opt(confidence, CAP_SHORT),
        help=VERDICT_HELP.get(kind) if kind else None,
        evidence=items,
        no_evidence=not evidence,
        more=more,
    )


def verdict_from_assessment(
    assessment: NoveltyAssessment, cite: Citations | None = None
) -> VerdictSection:
    from card_model import evidence_views

    return verdict_section(
        assessment.label, assessment.confidence, evidence_views(assessment), cite
    )


def start_view(idea: str, demo: bool = False, developer: bool = False) -> PanelView:
    """Row 2: the panel opens with the idea and the banner "Planning the research"."""
    return PanelView(
        demo=demo, state="running", banner=BANNER_PLANNING, selected="plan",
        developer=developer, plan=PlanSection(idea=_t(idea, CAP_IDEA)),
    )  # fmt: skip


def plan_section(view: Gate1View, cite: Citations | None = None) -> PlanSection:
    note = None
    if view.verdict_label is None and view.pivots_left > 0:
        n = view.pivots_left
        note = REFINE_NOTE.format(times=times(n))
    restated, restated_spans = rich(view.restated_idea, CAP_TEXT, cite)
    return PlanSection(
        idea=_t(view.idea, CAP_IDEA),
        restated=restated or None,
        restated_spans=restated_spans,
        topic=_t(topic_label(view.topic), CAP_SHORT) if view.topic else None,
        key_terms=tuple(_t(k, CAP_SHORT) for k in view.key_terms[:12]),
        questions=tuple(
            QuestionItem(
                label=_t(question_label(q.id, i), CAP_SHORT),
                question=_t(q.question, CAP_TEXT),
                queries=tuple(_t(s, CAP_SHORT) for s in q.search_queries[:6]),
                why=_t(q.rationale, CAP_TEXT),
            )
            for i, q in enumerate(view.sub_questions[:8])
        ),
        assumptions=tuple(_t(a, CAP_TEXT) for a in view.assumptions[:10]),
        avoided=tuple(_t(p, CAP_ID) for p in view.avoid_paper_ids[:20]),
        refine_note=note,
    )


def with_gate1(view: PanelView, gate: Gate1View, cite: Citations | None = None) -> PanelView:
    """Rows 4 and 8: plan filled; with a verdict the Verdict tab is complete and selected. A
    Gate 1 without a verdict starts a new plan, so verdict and experiment are cleared."""
    verdict = None
    if gate.verdict_label is not None:
        verdict = verdict_section(gate.verdict_label, gate.confidence, gate.evidence, cite)
    return view.model_copy(
        update={
            "state": "waiting",
            "banner": BANNER_WAITING,
            "selected": "verdict" if verdict is not None else "plan",
            "error": _opt(gate.error, CAP_ERROR),
            "plan": plan_section(gate, cite),
            "verdict": verdict,
            "experiment": None,
        }
    )


def _finding(f: FindingView, developer: bool) -> FindingItem:
    message = f.message if developer else _ID_PREFIX.sub("", f.message)
    row = f"{f.row_id} " if developer and f.row_id else ""
    return FindingItem(
        severity=STATUS_WORD.get(f.severity, "warn"),
        check=_t(row + check_label(f.check), CAP_SHORT),
        message=_t(message, CAP_ERROR),
    )


def _design_items(
    card: ExperimentCard, developer: bool, cite: Citations | None = None
) -> tuple[DesignItem, ...]:
    by_field: dict[str, list[FindingItem]] = {}
    llm: list[FindingItem] = []
    for f in card.findings:
        if f.check == "overclaiming" and f.origin == "deterministic" and f.ref in _DESIGN_FIELDS:
            by_field.setdefault(f.ref or "", []).append(_finding(f, developer))
        elif f.check == "overclaiming" and f.origin == "llm":
            llm.append(_finding(f, developer))

    def item(title: str, field: str, texts: tuple[str, ...]) -> DesignItem:
        shown = [rich(t, CAP_TEXT, cite) for t in texts]
        spans = tuple(sp for _, sp in shown) if any(sp for _, sp in shown) else ()
        return DesignItem(
            title=title,
            body=tuple(t for t, _ in shown),
            body_spans=spans,
            findings=tuple(by_field.get(field, [])),
        )

    items = [
        item("Rationale", "rationale", (card.rationale,)),
        item("Expected outcome", "expected_outcome", (card.expected_outcome,)),
        item("Falsified if", "falsified_if", (card.falsified_if,)),
        item("Threats to validity", "threats_to_validity", tuple(card.threats_to_validity[:10])),
    ]
    if llm:
        items.append(DesignItem(title="Overclaiming (model check)", body=(), findings=tuple(llm)))
    return tuple(items)


def _technical(card: ExperimentCard) -> TechnicalSection:
    ids = tuple(rid for r in card.checks for rid in r.row_ids)
    return TechnicalSection(
        experiment_id=_opt(card.config.experiment_id, CAP_SHORT) if card.config else None,
        template=_t(card.template or "none", CAP_SHORT),
        revision=card.revision,
        check_rows=tuple(_t(r, CAP_SHORT) for r in ids),
        fields=tuple(
            ParamItem(
                label=_t(p.name, CAP_SHORT),
                value=_t(p.value, CAP_SHORT),
                range=_t(p.bound, CAP_SHORT),
                why=_t(p.set_by, CAP_SHORT),
            )
            for p in card.params[:40]
        ),
    )


def experiment_section(
    card: ExperimentCard, developer: bool = False, cite: Citations | None = None
) -> ExperimentSection:
    designer = tuple(
        ParamItem(
            label=_t(p.label, CAP_SHORT),
            value=_t(p.value, CAP_SHORT),
            range=_t(p.range_text, CAP_SHORT),
            why=_t(p.rationale, CAP_SHORT),
            check=_t(p.check if developer else p.check_plain, CAP_SHORT),
        )
        for p in card.params
        if p.group == "designer"
    )[:40]
    fixed = tuple(
        ParamItem(label=_t(p.label, CAP_SHORT), value=_t(p.value, CAP_SHORT))
        for p in card.params
        if p.group == "fixed"
    )[:40]
    c = card.counts
    diagrams, diagram_note = card_diagrams(card, panel_text, developer)
    lead, lead_spans = rich(card.lead or "", CAP_TEXT, cite)
    return ExperimentSection(
        breadcrumb=_t(card.technical_breadcrumb if developer else card.breadcrumb, CAP_SHORT),
        title=_t(card.title, CAP_TEXT),
        lead=lead or None,
        lead_spans=lead_spans,
        banner=_t(card.banner, CAP_SHORT),
        verdict_line=_t(strip_sources(card.verdict_line), CAP_TEXT),
        design_note=DESIGN_ANYWAY_NOTE if card.design_anyway else None,
        passed=c.passed,
        warnings=c.warnings,
        blockers=c.blockers,
        count_labels=(
            f"{c.passed} passed",
            plural(c.warnings, "warning"),
            plural(c.blockers, "blocker"),
        ),
        run_grid=_opt(card.run_grid, CAP_SHORT),
        diagrams=diagrams,
        diagram_note=diagram_note,
        quote_blockers=tuple(_finding(f, developer) for f in card.quote_blockers[:MAX_FINDINGS]),
        checks=tuple(
            CheckItem(
                label=_t(
                    r.label if developer else (r.plain_label or check_label(r.key)), CAP_SHORT
                ),
                status=_t(r.detail or STATUS_WORD[r.status], CAP_SHORT),
            )
            for r in card.checks[:20]
        ),
        findings=tuple(_finding(f, developer) for f in card.findings[:MAX_FINDINGS]),
        params_intro=None if card.template_notice else PARAM_INTRO,
        designer_params=designer,
        fixed_params=fixed,
        compute=_opt(compute_value(card), CAP_TEXT),
        template_notice=_opt(card.template_notice, CAP_TEXT),
        design=_design_items(card, developer, cite),
        technical=_technical(card) if developer else None,
        more=MORE_IN_REPORT if len(card.findings) > MAX_FINDINGS else None,
    )


def with_gate2(
    view: PanelView,
    card: ExperimentCard,
    assessment: NoveltyAssessment,
    developer: bool = False,
    cite: Citations | None = None,
) -> PanelView:
    """Row 10: Experiment tab complete and selected, Verdict tab from the request's assessment."""
    return view.model_copy(
        update={
            "state": "waiting",
            "banner": BANNER_WAITING,
            "selected": "experiment",
            "error": _opt(card.error, CAP_ERROR),
            "verdict": verdict_from_assessment(assessment, cite),
            "experiment": experiment_section(card, developer, cite),
        }
    )


def decided(view: PanelView, banner: str, restart_idea: str | None = None) -> PanelView:
    """Right after a gate decision: only the banner changes and the panel shows it is working
    again; the selected tab stays (a tab changes only when a new artefact arrives). With
    ``restart_idea`` (refine, row 5) the Plan tab is cleared to the idea and the artefacts of
    the old plan are removed."""
    update: dict[str, Any] = {"state": "running", "banner": banner, "error": None}
    if restart_idea is not None:
        update |= {
            "plan": PlanSection(idea=_t(restart_idea, CAP_IDEA)),
            "verdict": None,
            "experiment": None,
            "selected": "plan",
        }
    return view.model_copy(update=update)


def report_section(state: Any, reason: StopReason | None, demo: bool = False) -> ReportSection:
    """Row 12 to 14: ``reason`` None means completed. Cost and calls come from the typed
    ``llm_calls`` of the final state (``state`` may be None: no cost line)."""
    values = cost_values(state)
    cost = None
    if values is not None:
        cost = f"Cost: ${values[0]:.4f} in {values[1]} LLM calls."
        if demo:
            cost += f" {RECORDED_RUN}"
    return ReportSection(
        status=REPORT_COMPLETED if reason is None else REPORT_STATUS[reason], cost=cost
    )


def _with_report(view: PanelView, report: ReportSection | None) -> dict[str, Any]:
    return {"report": report, "selected": "report"} if report is not None else {}


def finished(view: PanelView, report: ReportSection | None = None) -> PanelView:
    """Row 12: banner "Finished"; with ``report`` the Report tab is filled and selected."""
    update = {"state": "done", "banner": BANNER_FINISHED, "error": None}
    return view.model_copy(update={**update, **_with_report(view, report)})


def stopped(view: PanelView, reason: StopReason, report: ReportSection | None = None) -> PanelView:
    """Rows 13 and 14: the banner is the fixed line of the reason, the same as in the chat."""
    update = {"state": "stopped", "banner": STOP_LINES[reason], "error": None}
    return view.model_copy(update={**update, **_with_report(view, report)})
