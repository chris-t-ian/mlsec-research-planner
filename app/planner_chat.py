"""Chainlit layer of the "Research planner" profile: idea in, Gate 1, Gate 2 card, report.

Thin: the loop is planner_run.drive_graph, the views are gate1_model / card_model / run_end.
Progress per step is not shown yet (LogSink only).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import chainlit as cl
from card_render import ask_gate2
from gate1_render import ask_gate1
from planner_run import LogSink, run_planner
from run_end import RUN_FAILED, run_end_markdown

from mlsec_planner.agent.planner.wiring import Wiring, build_graph_deps
from mlsec_planner.config import ConfigError, Settings, get_settings
from mlsec_planner.llm import LLMConfigError
from mlsec_planner.retrieval.strategies import RetrievalDeps

logger = logging.getLogger("app.planner")

PLANNER_PROFILE = "Research planner"
WELCOME = (
    "Describe an ML security research idea. I map prior work, give a quote-backed verdict "
    "(already done, partially done, or among N papers judged) and design an experiment plan. "
    "You confirm the plan before the search (Gate 1) and the design card (Gate 2). "
    "Nothing is executed."
)
SETUP_ERROR = (
    "The planner is not configured correctly, so it cannot start. "
    "Please check config/settings.yaml and the API keys in .env."
)


def wiring_factory(settings: Settings, path: Path) -> Wiring:
    retrieval = RetrievalDeps.from_settings(settings)
    return build_graph_deps(settings, LogSink(), path, retrieval)


async def offload(fn: Callable[..., Any], *args: Any) -> Any:
    """Run a synchronous call (graph.invoke, wiring) off the event loop."""
    return await cl.make_async(fn)(*args)


async def welcome() -> None:
    await cl.Message(content=WELCOME).send()


async def handle_idea(idea: str) -> None:
    try:
        settings = get_settings()
        state = await run_planner(
            settings,
            idea,
            wiring_factory=wiring_factory,
            ask_gate1=ask_gate1,
            ask_gate2=ask_gate2,
            offload=offload,
        )
    except (ConfigError, LLMConfigError):
        logger.exception("Planner setup failed")
        await cl.Message(content=SETUP_ERROR).send()
        return
    except Exception:
        logger.exception("Planner run failed")
        await cl.Message(content=RUN_FAILED).send()
        return
    await cl.Message(content=run_end_markdown(state)).send()
