"""Prompt assembly for LLM nodes, shared by the nodes and by budget_guard (which estimates
a phase's cost from the very prompt the node will send).

Labels live in prompts/*.md templates; spotlighting (delimiters, boundary, escaping) is
code (spotlight.py).
"""

from __future__ import annotations

from collections.abc import Sequence

from mlsec_planner.agent.planner.prompt_files import PromptFiles
from mlsec_planner.agent.planner.spotlight import new_boundary, untrusted_block
from mlsec_planner.contracts import JudgeContext, ResearchPlan, SubQuestion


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


def judge_retry_message(prompts: PromptFiles, user: str, problems: Sequence[str]) -> str:
    """The first user message plus the reasons the previous answer was rejected. The
    problems quote the judge's own output, which may echo retrieved text: spotlighted."""
    block = untrusted_block(new_boundary(), {"kind": "rejected_answer"}, "\n".join(problems))
    return user + "\n\n" + prompts.render("judge_retry", problems=block)


def worker_prompt(prompts: PromptFiles, sub_question: SubQuestion) -> tuple[str, str]:
    """(system, first user message) of a literature worker. The sub-question is the plan the
    user approved at Gate 1, not retrieved text, so it is not spotlighted."""
    queries = "\n".join(f"- {q}" for q in sub_question.search_queries)
    user = prompts.render("worker_user", question=sub_question.question, search_queries=queries)
    return prompts.load("worker"), user
