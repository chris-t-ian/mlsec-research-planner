"""View model and Markdown of Gate 1 (pure: no chainlit, no plotly).

Same rules as the Experiment Card: no LLM call, every free-text value (idea, plan text,
verdict label, quotes, the request error) goes through ``escape_md``; typed values (numbers,
the topic literal) are shown as they are. The wording of the action lines is fixed here.
"""

from __future__ import annotations

from enum import StrEnum

from card_markdown import evidence_entry_lines
from card_model import EvidenceView, evidence_views
from pydantic import BaseModel, ConfigDict

from mlsec_planner.agent.planner.report_markdown import escape_md
from mlsec_planner.contracts import Gate1Decision, Gate1Request

REFINE_UNAVAILABLE = "Refine: not available, no pivots left."
CONTINUE_FIRST = "Continue: search the literature with this plan."
CONTINUE_DESIGN_ANYWAY = (
    "Continue: design anyway. The verdict is already done; the design will be a replication."
)
REFINE_TEXT = "Refine: give a refined idea text; it counts as a pivot after a verdict."
STOP_TEXT = "Stop: end the run here."
TIMEOUT_NOTICE = "No answer arrived in time, so the run was stopped after inactivity."


class Gate1Action(StrEnum):
    CONTINUE = "continue"
    REFINE = "refine"
    STOP = "stop"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class SubQuestionView(_Frozen):
    id: str
    question: str
    search_queries: tuple[str, ...]
    rationale: str


class Gate1View(_Frozen):
    idea: str
    pivot: int
    pivots_left: int
    restated_idea: str
    topic: str | None
    key_terms: tuple[str, ...]
    sub_questions: tuple[SubQuestionView, ...]
    assumptions: tuple[str, ...]
    avoid_paper_ids: tuple[str, ...]
    error: str | None
    verdict_label: str | None  # set after a verdict (assessment present)
    confidence: str | None
    evidence: tuple[EvidenceView, ...]
    actions: tuple[Gate1Action, ...]

    @property
    def design_anyway(self) -> bool:
        return self.verdict_label is not None


def build_gate1_view(request: Gate1Request) -> Gate1View:
    plan = request.plan
    out = plan.plan
    assessment = request.assessment
    actions = [Gate1Action.CONTINUE]
    if request.pivots_left > 0:
        actions.append(Gate1Action.REFINE)
    actions.append(Gate1Action.STOP)
    return Gate1View(
        idea=plan.idea,
        pivot=plan.pivot,
        pivots_left=request.pivots_left,
        restated_idea=out.restated_idea,
        topic=out.topic,
        key_terms=tuple(out.key_terms),
        sub_questions=tuple(
            SubQuestionView(
                id=q.id,
                question=q.question,
                search_queries=tuple(q.search_queries),
                rationale=q.rationale,
            )
            for q in out.sub_questions
        ),
        assumptions=tuple(out.assumptions),
        avoid_paper_ids=tuple(plan.avoid_paper_ids),
        error=request.error,
        verdict_label=assessment.label if assessment is not None else None,
        confidence=assessment.confidence if assessment is not None else None,
        evidence=evidence_views(assessment) if assessment is not None else (),
        actions=tuple(actions),
    )


def gate1_markdown(view: Gate1View) -> str:
    lines: list[str] = []
    if view.error:
        lines += [f"**Error:** {escape_md(view.error)}", ""]
    lines += [
        f"_Gate 1 · pivot {view.pivot} · pivots left {view.pivots_left}_",
        "",
        "## Research plan",
        "",
        f"**Idea:** {escape_md(view.idea)}",
        "",
        f"**Restated:** {escape_md(view.restated_idea)}",
        "",
        f"**Topic:** {view.topic or 'unsure'}",
        "",
        "**Key terms:** " + (", ".join(escape_md(t) for t in view.key_terms) or "none"),
        "",
        "**Sub-questions**",
    ]
    for q in view.sub_questions:
        lines += ["", f"- **{q.id}** {escape_md(q.question)}"]
        lines += [f"  - search: {escape_md(s)}" for s in q.search_queries]
        lines += [f"  - why: {escape_md(q.rationale)}"]
    if view.assumptions:
        lines += ["", "**Assumptions**", ""]
        lines += [f"- {escape_md(a)}" for a in view.assumptions]
    if view.avoid_paper_ids:
        lines += [
            "",
            "**Avoiding papers from the previous pivot:** "
            + ", ".join(escape_md(p) for p in view.avoid_paper_ids),
        ]
    if view.verdict_label is not None:
        lines += [
            "",
            "## Verdict so far",
            "",
            f"**{escape_md(view.verdict_label)}**",
            "",
            f"Confidence: {escape_md(view.confidence or '')}",
        ]
        if not view.evidence:
            lines += ["", "No closest work cited."]
        lines += evidence_entry_lines(view.evidence)
    return "\n".join(lines)


def actions_text(view: Gate1View) -> str:
    lines = [CONTINUE_DESIGN_ANYWAY if view.design_anyway else CONTINUE_FIRST]
    lines.append(REFINE_TEXT if Gate1Action.REFINE in view.actions else REFINE_UNAVAILABLE)
    lines.append(STOP_TEXT)
    return "\n\n".join(lines)


def decision_for_gate1(action: str, refined_idea: str | None, pivots_left: int) -> Gate1Decision:
    """Build the Gate1Decision. Raises ValueError / ValidationError for a refine without text
    or a refine with no pivots left (the caller shows the message and asks again)."""
    if action not in {a.value for a in Gate1Action}:
        raise ValueError(f"unknown action {action!r}")
    if action == Gate1Action.REFINE:
        if pivots_left <= 0:
            raise ValueError("no pivots left")
        text = (refined_idea or "").strip()
        return Gate1Decision(action="refine", refined_idea=text or None)
    return Gate1Decision(action=action)  # type: ignore[arg-type]
