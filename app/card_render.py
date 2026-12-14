"""Chainlit layer of the Experiment Card: sends the card and collects the Gate 2 decision.

Thin on purpose: all derivation is in card_model / card_diagram / card_markdown, the figure in
card_figure. Not yet wired into app/main.py: the live app does not run the planner graph, so
no ``Gate2Request`` reaches the UI there (see docs/decisions/stream-D.md).
"""

from __future__ import annotations

import chainlit as cl
from card_diagram import THREAT_NO_SKETCH, pipeline_spec, threat_spec
from card_figure import figure_from_spec
from card_markdown import card_markdown
from card_model import ActionKind, ExperimentCard, build_card, decision_for
from pydantic import ValidationError

from mlsec_planner.contracts import Gate2Decision, Gate2Request

_LABELS = {
    ActionKind.APPROVE: "Approve",
    ActionKind.REVISE: "Send back to designer",
    ActionKind.STOP: "Stop",
}


def card_elements(card: ExperimentCard) -> list[cl.Plotly]:
    elements: list[cl.Plotly] = []
    pipe = pipeline_spec(card)
    if pipe is not None:
        elements.append(
            cl.Plotly(
                name="Pipeline", figure=figure_from_spec(pipe), display="inline", size="large"
            )
        )
    threat = threat_spec(card)
    if threat is not None:
        elements.append(
            cl.Plotly(
                name="Threat model",
                figure=figure_from_spec(threat),
                display="inline",
                size="large",
            )
        )
    return elements


async def send_card(request: Gate2Request) -> ExperimentCard:
    card = build_card(request)
    body = card_markdown(card)
    if threat_spec(card) is None:
        body += f"\n\n{THREAT_NO_SKETCH}"
    await cl.Message(content=body, elements=card_elements(card)).send()
    return card


async def ask_gate2(request: Gate2Request) -> Gate2Decision:
    """Show the card and return the user's decision. Never returns None."""
    card = await send_card(request)
    while True:
        actions = [
            cl.Action(name=a.value, payload={"action": a.value}, label=_LABELS[a])
            for a in card.actions
        ]
        content = f"Revisions left: {card.revisions_left}"
        answer = await cl.AskActionMessage(content=content, actions=actions, timeout=3600).send()
        chosen = (answer or {}).get("payload", {}).get("action")
        if chosen not in {a.value for a in card.actions}:
            continue
        feedback: str | None = None
        if chosen == ActionKind.REVISE:
            reply = await cl.AskUserMessage(
                content="What should the designer change?", timeout=3600
            ).send()
            feedback = (reply or {}).get("output")
        try:
            return decision_for(chosen, feedback, card.revisions_left)
        except (ValidationError, ValueError):
            await cl.Message(content="Revise needs feedback text. Please choose again.").send()
