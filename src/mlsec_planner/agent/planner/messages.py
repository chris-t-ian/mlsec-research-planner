"""Prompt assembly for LLM nodes, shared by the nodes and by budget_guard (which estimates
a phase's cost from the very prompt the node will send).

Labels live in prompts/*.md templates; spotlighting (delimiters, boundary, escaping) is
code (spotlight.py).
"""

from __future__ import annotations

from collections.abc import Sequence

from mlsec_planner.agent.planner.prompt_files import PromptFiles
from mlsec_planner.agent.planner.spotlight import new_boundary, untrusted_block
from mlsec_planner.contracts import (
    TEMPLATES,
    CriticReport,
    DesignOut,
    ExperimentDesign,
    Gate2Decision,
    JudgeContext,
    NoveltyAssessment,
    ResearchPlan,
    SubQuestion,
)


def judge_prompt(
    prompts: PromptFiles, plan: ResearchPlan, context: JudgeContext
) -> tuple[str, str]:
    """(system, user) of the novelty judge. Passages are spotlighted with their ids; the
    text keeps its wording, so quotes copied from it match the stored Passage.text."""
    boundary = new_boundary()
    titles = {p.paper_id: p.title for p in context.papers}
    years = {p.paper_id: p.year for p in context.papers}
    passages = "\n".join(
        untrusted_block(
            boundary,
            {
                "passage_id": p.passage_id,
                "paper_id": p.paper_id,
                "title": titles.get(p.paper_id),
                "year": years.get(p.paper_id),
                "section": p.section,
                "kind": p.kind,
            },
            p.text,
        )
        for p in context.passages
    )
    sub_questions = "\n".join(f"{q.id}: {q.question}" for q in plan.plan.sub_questions)
    user = prompts.render(
        "judge_user", idea=plan.idea, sub_questions=sub_questions, passages=passages
    )
    return prompts.load("judge"), user


def judge_retry_message(prompts: PromptFiles, problems: Sequence[str]) -> str:
    """The retry turn only (the reasons the previous answer was rejected); it follows the
    original user message and the rejected answer as history. The problems quote the judge's
    own output, which may echo retrieved text: spotlighted."""
    block = untrusted_block(new_boundary(), {"kind": "rejected_answer"}, "\n".join(problems))
    return prompts.render("judge_retry", problems=block)


def worker_prompt(
    prompts: PromptFiles, sub_question: SubQuestion, *, pivot: int = 0, round: int = 0
) -> tuple[str, str]:
    """(system, first user message) of a literature worker. The sub-question is the plan the
    user approved at Gate 1, not retrieved text, so it is not spotlighted.

    Later rounds and pivots append one line naming them. Without it the first request of a
    worker is byte-identical in every round, so a demo recording (key = request) keeps only
    the last round's answer for it and the follow-up requests of the earlier rounds (which
    contain that answer) can never hit again. Pivot 0, round 0 is unchanged."""
    queries = "\n".join(f"- {q}" for q in sub_question.search_queries)
    user = prompts.render("worker_user", question=sub_question.question, search_queries=queries)
    if pivot or round:
        user += f"\n\nPlan revision: {pivot}. Search round: {round + 1}."
    return prompts.load("worker"), user


def designer_prompt(
    prompts: PromptFiles,
    plan: ResearchPlan,
    assessment: NoveltyAssessment,
    *,
    template: str | None,
    critic: CriticReport | None = None,
    gate2: Gate2Decision | None = None,
    design: DesignOut | None = None,
    previous: ExperimentDesign | None = None,
) -> tuple[str, str]:
    """(system, user) of the experiment designer, for the prose call (design None) and the
    config call (design = the prose just produced). The assessment (quotes, overlaps, gaps)
    derives from retrieved text and the critic/Gate 2 input from LLM output or the user, so
    all of it is spotlighted data. `previous` (revision > 0) is the last design and config,
    LLM output, spotlighted as one block without the template's FIXED_FIELDS; only the
    labels in designer_user.md are instructions."""
    boundary = new_boundary()
    j = assessment.judgement

    def block(kind: str, text: str) -> str:
        return untrusted_block(boundary, {"kind": kind}, text) if text.strip() else "none"

    closest = "\n".join(
        f"{c.paper_id}\noverlap: {c.overlap}\ndifference: {c.difference}\n"
        + "\n".join(f'quote ({q.passage_id}): "{q.quote}"' for q in c.quotes)
        for c in j.closest_work
    )
    revision = "\n".join(
        [
            f"critic {f.severity} [{f.check}]: {f.message}"
            for f in (critic.findings if critic else [])
        ]
        + ([f"user feedback: {gate2.feedback}"] if gate2 and gate2.feedback else [])
    )
    previous_text = ""
    if previous is not None:
        previous_text = previous.design.model_dump_json(indent=1)
        if previous.config is not None:
            fixed = TEMPLATES[previous.config.template].FIXED_FIELDS
            previous_text += "\n" + previous.config.model_dump_json(indent=1, exclude=set(fixed))
    user = prompts.render(
        "designer_user",
        idea=plan.idea,
        topic=str(plan.plan.topic or "none"),
        template=template or "none (prose-only design)",
        verdict=assessment.label,
        open_gaps=block("open_gaps", "\n".join(j.open_gaps)),
        closest_work=block("closest_work", closest),
        revision_input=block("revision_input", revision),
        previous_design=block("previous_design", previous_text),
        design=block("design", design.model_dump_json(indent=1)) if design else "none yet",
    )
    return prompts.load("designer"), user
