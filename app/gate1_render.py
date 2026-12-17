"""Chainlit layer of Gate 1: sends the plan (and verdict) and collects the decision."""

from __future__ import annotations

from collections.abc import Callable

import chainlit as cl
from chainlit.utils import utc_now
from citations import Citations
from gate1_model import (
    BUTTON_DESIGN_ANYWAY,
    BUTTON_REFINE,
    BUTTON_START,
    BUTTON_STOP,
    TIMEOUT_NOTICE,
    Gate1Action,
    Gate1View,
    actions_text,
    build_gate1_view,
    decision_for_gate1,
    gate1_markdown,
)
from idea_check import check_idea
from pydantic import ValidationError

from mlsec_planner.config import get_settings
from mlsec_planner.contracts import Gate1Decision, Gate1Request

PLAN_COPY = "Research plan - text copy"
PLAN_VERDICT_COPY = "Research plan and verdict - text copy"


async def send_text_copy(name: str, markdown: str, parent_id: str | None = None) -> None:
    """The full Markdown of a gate as one collapsed step (readable in a reopened chat and with
    the panel closed). ``markdown`` comes from the escaping renderers. ``parent_id``: the
    progress card the copy sits inside (user view); None keeps it a top-level row."""
    step = cl.Step(
        name=name, type="tool", show_input=False, default_open=False, parent_id=parent_id
    )
    step.output = markdown
    step.start = step.end = utc_now()
    await step.send()


async def send_plan_copy(
    view: Gate1View,
    developer: bool = False,
    cite: Citations | None = None,
    parent_id: str | None = None,
) -> None:
    name = PLAN_VERDICT_COPY if view.verdict_label is not None else PLAN_COPY
    await send_text_copy(name, gate1_markdown(view, developer=developer, cite=cite), parent_id)


async def timed_out(on_timeout: Callable[[], None] | None) -> None:
    """A gate question ran into its timeout: tell the user, tell the caller."""
    if on_timeout is not None:
        on_timeout()
    await cl.Message(content=TIMEOUT_NOTICE).send()


def button_label(action: Gate1Action, design_anyway: bool) -> str:
    if action == Gate1Action.CONTINUE:
        return BUTTON_DESIGN_ANYWAY if design_anyway else BUTTON_START
    return BUTTON_REFINE if action == Gate1Action.REFINE else BUTTON_STOP


async def ask_gate1(
    request: Gate1Request, on_timeout: Callable[[], None] | None = None
) -> Gate1Decision:
    """Ask Gate 1 (the plan itself is in the panel and in the text copy the caller sent) and
    return the user's decision. Never returns None."""
    view: Gate1View = build_gate1_view(request)
    while True:
        actions = [
            cl.Action(
                name=a.value, payload={"action": a.value}, label=button_label(a, view.design_anyway)
            )
            for a in view.actions
        ]
        answer = await cl.AskActionMessage(
            content=actions_text(view), actions=actions, timeout=3600
        ).send()
        if answer is None:  # timeout: stop instead of asking forever with the wiring open
            await timed_out(on_timeout)
            return Gate1Decision(action="stop")
        chosen = answer.get("payload", {}).get("action")
        if chosen not in {a.value for a in view.actions}:
            continue
        refined: str | None = None
        if chosen == Gate1Action.REFINE:
            reply = await cl.AskUserMessage(content="Your refined idea:", timeout=3600).send()
            if reply is None:
                await timed_out(on_timeout)
                return Gate1Decision(action="stop")
            refined = reply.get("output")
            if isinstance(refined, str) and refined.strip():
                checked = check_idea(refined, get_settings())
                if not checked.ok:
                    await cl.Message(content=f"{checked.message} Please choose again.").send()
                    continue
                refined = checked.text
        try:
            return decision_for_gate1(chosen, refined, view.pivots_left)
        except (ValidationError, ValueError):
            await cl.Message(content="Refine needs an idea text. Please choose again.").send()
