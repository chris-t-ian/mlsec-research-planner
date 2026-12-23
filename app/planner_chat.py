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
import milestones
from card_model import ActionKind, build_card
from card_render import ask_gate2, show_card
from citations import CitationStore
from demo_mode import REPLAY_MISS_LINE, badge, chat_start, recording_problem
from gate1_model import Gate1Action, build_gate1_view, verdict_head
from gate1_render import ask_gate1, send_plan_copy
from idea_check import check_idea
from panel_model import (
    BANNER_DESIGNING,
    BANNER_REPLANNING,
    BANNER_REVISING,
    BANNER_SEARCHING,
    BANNER_WRITING,
    StopReason,
    stop_reason_for,
)
from panel_render import PANEL_ELEMENT_ID, ChainlitPanel, PanelController
from phase_model import PhaseTracker
from placement import detach_from_run_step
from planner_run import new_run_id, run_planner
from progress_card import EndKind, GateKind, end_kind_for
from progress_cards import SHOW_PANEL_ACTION, SHOW_PANEL_LABEL, CardController
from progress_model import PREPARING
from progress_render import ChainlitLayer, ChainlitStatus, ProgressSink, QuietLayer
from run_end import RUN_FAILED, SETUP_ERROR, run_end_markdown
from saved_workspace import save_workspace
from shown import card_texts, gate1_texts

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
from mlsec_planner.tracing import make_run_tracer

logger = logging.getLogger("app.planner")

WELCOME = (
    "### Machine Learning Privacy and Security Research Planner\n\n"
    "Describe a research idea. I map prior work, give a quote-backed verdict and design an "
    "experiment plan. You confirm the plan before the search and review the experiment plan "
    "before it is final. Nothing is executed."
)
INVALID_IDEA = "Please enter your research idea as text."


RECORD_COMMIT_ERROR = (
    "The run finished, but its recorded answers could not be saved for demo mode. "
    "The report above is unaffected."
)


DEVELOPER_KEY = "developer_view"


def developer_view() -> bool:
    """The "Developer view" switch of this chat session (off by default)."""
    try:
        return bool(cl.user_session.get(DEVELOPER_KEY))
    except Exception:  # no session (tests, startup): the user view
        return False


def set_developer_view(value: Any) -> None:
    cl.user_session.set(DEVELOPER_KEY, value is True)


async def send_settings() -> None:
    """The chat settings: one switch, "Developer view" (step rows, ids, technical details)."""
    settings = await cl.ChatSettings(
        [
            cl.input_widget.Switch(
                id=DEVELOPER_KEY,
                label="Developer view",
                initial=False,
                description="Show every step of the run, check ids and technical details.",
            )
        ]
    ).send()
    set_developer_view(settings.get(DEVELOPER_KEY))


PANEL_KEY = "research_panel"
NO_PANEL_LINE = "The workspace is only available while the run is open."


def show_panel_actions() -> list[cl.Action]:
    """The "Show panel" button for a NEW milestone or run-end message. Never for an
    AskActionMessage (the button would answer the gate); buttons on older messages grey out
    once an ask is answered."""
    return [cl.Action(name=SHOW_PANEL_ACTION, payload={}, label=SHOW_PANEL_LABEL)]


def _remember_panel(panel: PanelController | None) -> None:
    try:
        cl.user_session.set(PANEL_KEY, panel)
    except Exception:  # no session (tests)
        logger.debug("No session to keep the panel in")


async def show_panel() -> None:
    """Callback of the "Show panel" button: send the controller's current view again under a
    new key (no LLM, no core call). Without a panel for this session: one fixed line."""
    try:
        panel = cl.user_session.get(PANEL_KEY)
    except Exception:
        panel = None
    if panel is None or not await panel.reshow():
        await cl.Message(content=NO_PANEL_LINE).send()


LAST_ACTION_KEY = "show_panel_message"


async def save_panel(panel: PanelController) -> None:
    """Keep a copy of the panel's current view in this chat, for the history view (see
    ``saved_workspace``). Never raises."""
    await save_workspace(panel.view, panel.run_id)


async def send_with_panel_action(text: str) -> None:
    """Send ``text`` with the "Show panel" button and take the button off the message that had
    it before: only the newest message carries it (``Message.remove_actions``, Chainlit 2.12)."""
    message = cl.Message(content=text, actions=show_panel_actions())
    await message.send()
    try:
        previous = cl.user_session.get(LAST_ACTION_KEY)
        cl.user_session.set(LAST_ACTION_KEY, message)
    except Exception:  # no session (tests): nothing to remember
        previous = None
    if previous is not None:
        try:
            await previous.remove_actions()
        except Exception:  # a stale button is clutter, never an error
            logger.exception("Removing the old Show panel button failed")


async def send_milestone(text: str) -> None:
    await send_with_panel_action(text)


def wiring_factory(
    settings: Settings,
    path: Path,
    sink: EventSink,
    staged: RunReplayStore | None = None,
) -> Wiring:
    """The run's tools. Loading the paper index and the embedding model takes seconds (about 5 s
    on the dev Mac, longer on the first run), so a sink that has a setup status (ProgressSink)
    shows one first."""
    preparing = getattr(sink, "preparing", None)
    if callable(preparing):
        preparing(PREPARING)
    retrieval = RetrievalDeps.from_settings(settings)
    return build_graph_deps(settings, sink, path, retrieval, replay_store=staged)


async def offload(fn: Callable[..., Any], *args: Any) -> Any:
    """Run a synchronous call (graph.invoke, wiring) off the event loop."""
    return await cl.make_async(fn)(*args)


async def welcome() -> None:
    """Chat start messages, decided by demo_mode.chat_start (replay with a good recording sends
    none, so the Chainlit welcome screen with the starters stays visible)."""
    try:
        settings = get_settings()
        replay_mode, sources_demo = settings.llm.replay_mode, settings.sources.demo_mode
        problem = recording_problem(replay_mode, settings.paths.resolve().cache_dir)
    except ConfigError:
        await cl.Message(content=WELCOME).send()  # the run reports the setup error
        return
    start = chat_start(replay_mode, sources_demo, problem)
    if start.welcome:
        await cl.Message(content=WELCOME).send()
    if start.notice:
        await cl.Message(content="\n\n".join(start.notice)).send()
    if start.problem:
        await cl.Message(content=start.problem).send()


async def handle_idea(idea: str) -> None:
    detach_from_run_step()  # messages and progress rows are siblings: time order
    developer = developer_view()
    # developer view: step rows and the status row as before; user view: progress cards
    layer = ChainlitLayer() if developer else QuietLayer()
    cards = None if developer else CardController(fallback=send_milestone)
    panel: PanelController | None = None
    tracker = PhaseTracker()  # the live stepper of this run
    citations = CitationStore()  # author-year labels, set from the graph state at each gate

    def on_phase(kind: str, step_id: str, payload: Any, meta: dict[str, Any] | None) -> None:
        if tracker.feed(kind, step_id, payload, meta) and panel is not None:
            panel.phases_changed()  # worker thread: coalesced, returns at once

    sink = ProgressSink(  # one per run
        layer,
        cl.run_sync,
        ChainlitStatus() if cards is None else cards.status,
        send_milestone if cards is None else cards.notify,
        on_phase,
        cards,
    )

    timeout = {"hit": False}

    def on_timeout() -> None:
        timeout["hit"] = True

    async def card_parent() -> str | None:
        """The open progress card (user view): the text copy sits inside it."""
        return None if cards is None else await cards.parent_id()

    async def decided(banner: str, restart_idea: str | None = None) -> None:
        if panel is not None:
            await panel.decided(banner, restart_idea)

    async def stopped_by_decision() -> None:
        if panel is not None:
            await panel.stop(StopReason.TIMEOUT if timeout["hit"] else StopReason.USER)

    async def gate1(request: Gate1Request) -> Gate1Decision:
        view = build_gate1_view(request)
        tracker.gate1_open(view.verdict_label is not None)
        cite = citations.for_display((e.paper_id for e in view.evidence), gate1_texts(view))
        if panel is not None:
            await panel.gate1(view, cite)
            await save_panel(panel)

        async def show() -> None:
            if view.verdict_label is not None:
                await sink.say_verdict(verdict_head(view.verdict_label))
            parent = await card_parent()
            if parent is None:  # developer view: a top-level row, as before
                await send_plan_copy(view, developer, cite)
            else:
                await send_plan_copy(view, developer, cite, parent)

        if cards is not None:
            cards.set_gate(GateKind.VERDICT if view.verdict_label is not None else GateKind.PLAN)

        await sink.suspend(show)  # close the open steps, then copy, status, gate message
        decision = await ask_gate1(request, on_timeout)
        tracker.gate1_decided(decision.action)
        if decision.action == Gate1Action.CONTINUE:
            await sink.say(
                milestones.DESIGN_ANYWAY if view.design_anyway else milestones.PLAN_APPROVED
            )
            await decided(BANNER_DESIGNING if view.design_anyway else BANNER_SEARCHING)
        elif decision.action == Gate1Action.REFINE:
            await sink.say(milestones.IDEA_REFINED)
            await decided(BANNER_REPLANNING, decision.refined_idea or view.idea)
        else:
            await stopped_by_decision()
        return decision

    async def gate2(request: Gate2Request) -> Gate2Decision:
        card = build_card(request)
        tracker.gate2_open()
        cite = citations.for_display((e.paper_id for e in card.evidence), card_texts(card))
        if panel is not None:
            await panel.gate2(card, request.assessment, cite)
            await save_panel(panel)
        if cards is not None:
            cards.set_gate(GateKind.EXPERIMENT)

        async def show() -> None:
            parent = await card_parent()
            if parent is None:
                await show_card(card, developer, cite)
            else:
                await show_card(card, developer, cite, parent)

        await sink.suspend(show)
        decision = await ask_gate2(request, on_timeout, card)
        tracker.gate2_decided(
            str(decision.action), card.revision + 1, card.revision + card.revisions_left
        )
        if decision.action == ActionKind.APPROVE:
            await sink.say(milestones.EXPERIMENT_APPROVED)
            await decided(BANNER_WRITING)
        elif decision.action == ActionKind.REVISE:
            total = card.revision + card.revisions_left
            await sink.say(milestones.sent_back(card.revision + 1, total))
            await decided(BANNER_REVISING)
        else:
            await stopped_by_decision()
        return decision

    staged: RunReplayStore | None = None  # one per run (record and replay), None when off
    recording = False
    state: Any = None
    commit_failed = False
    setup_failed = False
    failure: StopReason | None = None
    try:
        settings = get_settings()
        # typed setting (read only); a settings stand-in without it just gives no seed
        max_rounds = getattr(getattr(settings, "planner", None), "max_lit_rounds", None)
        tracker.seed_max_rounds(max_rounds)
        if cards is not None:
            cards.seed_max_rounds(max_rounds)
        checked = check_idea(idea, settings)  # the one place the idea is prepared
        if not checked.ok:
            await cl.Message(content=checked.message or INVALID_IDEA).send()
            return
        header = badge(settings.llm.replay_mode)
        if header:
            await cl.Message(content=header).send()
        staged = open_run_store(settings)  # per-run occurrence keys; None when off
        recording = settings.llm.replay_mode == "record"
        run_id = new_run_id()
        panel = PanelController(
            ChainlitPanel(PANEL_ELEMENT_ID),
            run_id,
            cl.run_sync,
            demo=settings.llm.replay_mode == "replay",
            developer=developer,
            phases=tracker.snapshot,
        )
        _remember_panel(panel)
        await panel.start(checked.text)
        state = await run_planner(
            settings,
            checked.text,
            wiring_factory=lambda s, p: wiring_factory(s, p, sink, staged),
            ask_gate1=gate1,
            ask_gate2=gate2,
            offload=offload,
            on_papers=citations.set_papers,
            tracer=make_run_tracer(settings, tags=["app"]),
        )
    except (ConfigError, LLMConfigError):
        logger.exception("Planner setup failed")
        setup_failed = True
        await cl.Message(content=SETUP_ERROR).send()
        return
    except ReplayMissError:  # by type; GuardedReplayMissError is a subclass
        logger.warning("Planner run stopped: step not recorded for demo mode")
        failure = StopReason.REPLAY_MISS
        await _end_line(REPLAY_MISS_LINE, panel)
        return
    except Exception:
        logger.exception("Planner run failed")
        failure = StopReason.ERROR
        await _end_line(RUN_FAILED, panel)
        return
    finally:
        sink.completed = state is not None and state.get("status") == RunStatus.COMPLETED
        if cards is not None:
            ended = StopReason.ERROR if setup_failed and failure is None else failure
            cards.set_end(_card_end(state, ended, timeout["hit"], sink))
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
        if panel is not None:
            await end_panel(panel, state, failure, setup_failed, timeout["hit"], sink, tracker)
            if not setup_failed:
                await save_panel(panel)
    if state.get("assessment") is not None:  # the verdict milestone, if no earlier trigger said it
        await sink.say_verdict(verdict_head(state["assessment"].label))
    end = run_end_markdown(
        state,
        timeout["hit"],
        sink.replay_miss_seen,
        getattr(sink, "replay_miss_step", None),
    )
    await send_with_panel_action(end)
    if commit_failed:
        await cl.Message(content=RECORD_COMMIT_ERROR).send()


async def _end_line(text: str, panel: PanelController | None) -> None:
    """A friendly end line; it carries "Show panel" only while a panel is open."""
    if panel is not None and panel.opened:
        await send_with_panel_action(text)
    else:
        await cl.Message(content=text).send()


async def end_panel(
    panel: PanelController,
    state: Any,
    failure: StopReason | None,
    setup_failed: bool,
    timed_out: bool,
    sink: Any,
    tracker: PhaseTracker | None = None,
) -> None:
    """Rows 12 to 14: the banner of the panel at the end of a run (fixed lines only)."""
    if setup_failed:
        _remember_panel(None)
        await panel.close()  # setup errors before the run keep the panel closed
        return
    if failure is None and state is None:  # cancelled (the stop button): stopped by the user
        failure = StopReason.USER
    if failure is None:
        completed = state.get("status") == RunStatus.COMPLETED  # the status decides, not a report
        failure = stop_reason_for(
            state.get("status", RunStatus.RUNNING),
            completed,
            timed_out,
            getattr(sink, "replay_miss_seen", False),
        )
    if failure is None:
        if tracker is not None:
            tracker.complete()
        await panel.finish(panel.report_for(state, None))
    else:
        if tracker is not None:
            tracker.stop()
        await panel.stop(failure, panel.report_for(state, failure))


def _card_end(state: Any, failure: StopReason | None, timed_out: bool, sink: Any) -> EndKind:
    """How the last card ends: the same reason ``end_panel`` derives, never "done" for a run
    that did not complete."""
    if failure is None and state is None:
        failure = StopReason.USER  # cancelled
    if failure is None:
        failure = stop_reason_for(
            state.get("status", RunStatus.RUNNING),
            state.get("status") == RunStatus.COMPLETED,
            timed_out,
            getattr(sink, "replay_miss_seen", False),
        )
    return end_kind_for(failure)
