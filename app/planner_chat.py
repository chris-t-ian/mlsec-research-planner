"""Chainlit layer of the research planner: idea in, Gate 1, Gate 2 card, report.

Thin: the loop is planner_run.drive_graph, the views are gate1_model / card_model / run_end.
Progress is shown as steps by progress_render.ProgressSink (one sink per run).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import chainlit as cl
from card_render import ask_gate2
from demo_mode import REPLAY_MISS_LINE, badge, recording_problem, welcome_lines
from gate1_render import ask_gate1
from idea_check import check_idea
from placement import detach_from_run_step
from planner_run import run_planner
from progress_render import ChainlitLayer, ChainlitStatus, ProgressSink
from run_end import RUN_FAILED, run_end_markdown

from mlsec_planner.agent.planner.wiring import Wiring, build_graph_deps
from mlsec_planner.config import ConfigError, Settings, get_settings
from mlsec_planner.contracts import (
    Gate1Decision,
    Gate1Request,
    Gate2Decision,
    Gate2Request,
    RunStatus,
)
from mlsec_planner.events import EventSink
from mlsec_planner.llm import LLMConfigError, ReplayMissError, open_run_store
from mlsec_planner.llm_replay import RunReplayStore, commit_staged
from mlsec_planner.retrieval.strategies import RetrievalDeps

logger = logging.getLogger("app.planner")

WELCOME = (
    "Describe an ML security research idea. I map prior work, give a quote-backed verdict "
    "(already done, partially done, or no prior work found among N papers judged) and design "
    "an experiment plan. You confirm the research plan before the search and review the "
    "experiment plan before it is final. Nothing is executed."
)
INVALID_IDEA = "Please enter your research idea as text."
SETUP_ERROR = (
    "The planner is not configured correctly, so it cannot start. "
    "Please check config/settings.yaml and the API keys in .env."
)


RECORD_COMMIT_ERROR = (
    "The run finished, but its recorded answers could not be saved for demo mode. "
    "The report above is unaffected."
)


def wiring_factory(
    settings: Settings,
    path: Path,
    sink: EventSink,
    staged: RunReplayStore | None = None,
) -> Wiring:
    retrieval = RetrievalDeps.from_settings(settings)
    return build_graph_deps(settings, sink, path, retrieval, replay_store=staged)


async def offload(fn: Callable[..., Any], *args: Any) -> Any:
    """Run a synchronous call (graph.invoke, wiring) off the event loop."""
    return await cl.make_async(fn)(*args)


def _mode_values() -> tuple[str, bool]:
    settings = get_settings()
    return settings.llm.replay_mode, settings.sources.demo_mode


async def welcome() -> None:
    await cl.Message(content=WELCOME).send()
    try:
        lines = welcome_lines(*_mode_values())
    except ConfigError:
        return  # the run reports the setup error
    if lines:
        await cl.Message(content="\n\n".join(lines)).send()
    settings = get_settings()
    problem = recording_problem(settings.llm.replay_mode, settings.paths.resolve().cache_dir)
    if problem:
        await cl.Message(content=problem).send()


async def handle_idea(idea: str) -> None:
    detach_from_run_step()  # messages and progress rows are siblings: time order
    sink = ProgressSink(ChainlitLayer(), cl.run_sync, ChainlitStatus())  # one sink per run

    timeout = {"hit": False}

    def on_timeout() -> None:
        timeout["hit"] = True

    async def gate1(request: Gate1Request) -> Gate1Decision:
        await sink.suspend()  # close the open steps before the gate UI
        return await ask_gate1(request, on_timeout)

    async def gate2(request: Gate2Request) -> Gate2Decision:
        await sink.suspend()
        return await ask_gate2(request, on_timeout)

    staged: RunReplayStore | None = None  # one per run (record and replay), None when off
    recording = False
    state: Any = None
    commit_failed = False
    try:
        settings = get_settings()
        checked = check_idea(idea, settings)  # the one place the idea is prepared
        if not checked.ok:
            await cl.Message(content=checked.message or INVALID_IDEA).send()
            return
        header = badge(settings.llm.replay_mode)
        if header:
            await cl.Message(content=header).send()
        staged = open_run_store(settings)  # per-run occurrence keys; None when off
        recording = settings.llm.replay_mode == "record"
        state = await run_planner(
            settings,
            checked.text,
            wiring_factory=lambda s, p: wiring_factory(s, p, sink, staged),
            ask_gate1=gate1,
            ask_gate2=gate2,
            offload=offload,
        )
    except (ConfigError, LLMConfigError):
        logger.exception("Planner setup failed")
        await cl.Message(content=SETUP_ERROR).send()
        return
    except ReplayMissError:  # by type; GuardedReplayMissError is a subclass
        logger.warning("Planner run stopped: step not recorded for demo mode")
        await cl.Message(content=REPLAY_MISS_LINE).send()
        return
    except Exception:
        logger.exception("Planner run failed")
        await cl.Message(content=RUN_FAILED).send()
        return
    finally:
        await sink.close_all()
        if staged is not None and recording:  # replay mode never commits
            # Also reached on error, stop and cancellation (state is None then): discard.
            completed = state is not None and state.get("status") == RunStatus.COMPLETED
            try:
                if completed:
                    await offload(lambda: commit_staged(staged, completed=True))
                else:
                    commit_staged(staged, completed=False)  # in-memory discard, no await
            except Exception:  # ReplayStoreError, sqlite3 errors, OSError: never reach the UI
                logger.error("Recorded answers could not be committed", exc_info=True)
                commit_failed = True
    end = run_end_markdown(
        state,
        timeout["hit"],
        sink.replay_miss_seen,
        getattr(sink, "replay_miss_step", None),
    )
    await cl.Message(content=end).send()
    if commit_failed:
        await cl.Message(content=RECORD_COMMIT_ERROR).send()
