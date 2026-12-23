"""Chainlit layer of the research workspace panel.

``PanelLayer`` is what the controller needs from the UI (``ChainlitPanel`` in the app, a fake
in tests). ``PanelController`` holds the current ``PanelView`` of one run, replaces it atomically
under a lock and sends every update with a NEW element key (``f"{run_id}:{rev}"``) and the SAME
element id; the frontend replaces the element in place. Updates come at run start, at the gates
and at the run end, plus the live stepper (``phases_changed``, any thread): stepper updates
COALESCE (one scheduled send that reads the newest stepper after the minimum gap, never a queue)
and never hold the send lock while they wait, so a gate update is not delayed behind them.

A render failure is logged (no content) and never breaks the run or a gate.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Callable, Coroutine
from typing import Any, Protocol

import chainlit as cl
from card_model import ExperimentCard
from citations import Citations
from gate1_model import Gate1View
from panel_model import (
    STOP_LINES,
    PanelView,
    ReportSection,
    StopReason,
    decided,
    finished,
    report_section,
    start_view,
    stopped,
    with_gate1,
    with_gate2,
)
from phase_model import PhaseItem

from mlsec_planner.contracts import NoveltyAssessment

logger = logging.getLogger("app.panel")

PANEL_TITLE = "Research workspace"
ELEMENT_NAME = "Workspace"
PANEL_ELEMENT_ID = "research-panel"  # one side element per session, shared by every run

# Minimum time between two consecutive ``set_elements`` calls of one run. Every call closes and
# reopens the sidebar (spike K1); a second call that arrives during that animation leaves the
# sidebar closed (browser evidence: Gate 2 right after "Design anyway", replayed designer and
# critic answer within about a second). The controller waits inside its send lock until this
# gap has passed since the previous send finished, so the newest view is the one sent.
PANEL_MIN_GAP_S = 1.2

Run = Callable[[Coroutine[Any, Any, None]], Any]
Change = Callable[[PanelView], PanelView]
Phases = Callable[[], tuple[PhaseItem, ...]]


class PanelLayer(Protocol):
    async def show(self, view: PanelView, key: str) -> None: ...

    async def close(self, key: str) -> None: ...


class ChainlitPanel:
    """One ``cl.CustomElement`` (id fixed per session) in the element sidebar.

    ``display="side"`` is required: the Chainlit 2.12.0 message list closes the sidebar on every
    change of the session elements unless an element has display "side", and it shows ALL side
    elements. So there must be exactly one side element per session: every run and every update
    uses the same ``element_id`` (the frontend replaces an element with the same id in place), and
    ``close`` removes it again.
    """

    def __init__(self, element_id: str) -> None:
        self._id = element_id

    async def show(self, view: PanelView, key: str) -> None:
        element = cl.CustomElement(
            id=self._id, name=ELEMENT_NAME, props=view.to_props(), display="side"
        )
        await cl.ElementSidebar.set_title(PANEL_TITLE)
        await cl.ElementSidebar.set_elements([element], key=key)

    async def close(self, key: str) -> None:
        await cl.ElementSidebar.set_elements([], key=key)
        # the element stays in the session list otherwise (and would keep the sidebar "side")
        await cl.CustomElement(id=self._id, name=ELEMENT_NAME, props={}, display="side").remove()


class PanelController:
    def __init__(
        self,
        layer: PanelLayer,
        run_id: str,
        run: Run | None = None,
        *,
        demo: bool = False,
        developer: bool = False,
        phases: Phases | None = None,
        min_gap_s: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Coroutine[Any, Any, None]] = asyncio.sleep,
    ) -> None:
        self._layer = layer
        self._run_id = run_id
        self._run = run  # hands a coroutine to the event loop from a worker thread
        self._demo = demo
        self._developer = developer
        self._phases = phases  # the live stepper of this run (PhaseTracker.snapshot)
        self._phase_pending = False  # a coalesced stepper update is already scheduled
        self._ended = False  # finish, stop or close ran: no stepper flush may send after it
        self._flush_task: asyncio.Task[None] | None = None
        self._state = threading.Lock()  # view and rev
        self._send: asyncio.Lock | None = None  # keeps sends in rev order
        self._view: PanelView | None = None
        self._rev = 0
        self._opened = False
        self._min_gap = PANEL_MIN_GAP_S if min_gap_s is None else min_gap_s
        self._clock = clock
        self._sleep = sleep
        self._last_send: float | None = None  # clock value when the previous send finished

    @property
    def view(self) -> PanelView | None:
        with self._state:
            return self._view

    @property
    def opened(self) -> bool:
        return self._opened

    @property
    def run_id(self) -> str:
        return self._run_id

    # -- the states of spec section 8 (rows 2, 4, 8, 10, 12, 13, 14)

    async def start(self, idea: str) -> None:
        await self.apply(lambda _old: start_view(idea, self._demo, self._developer))

    async def gate1(self, gate: Gate1View, cite: Citations | None = None) -> None:
        await self.apply(lambda old: with_gate1(self._base(old, gate.idea), gate, cite))

    async def gate2(
        self, card: ExperimentCard, assessment: NoveltyAssessment, cite: Citations | None = None
    ) -> None:
        developer = self._developer
        await self.apply(
            lambda old: with_gate2(self._base(old, ""), card, assessment, developer, cite)
        )

    async def decided(self, banner: str, restart_idea: str | None = None) -> None:
        """One update right after a gate decision (a fixed banner, see ``panel_model.decided``)."""
        if self._view is not None:
            await self.apply(lambda old: decided(old, banner, restart_idea))

    async def finish(self, report: ReportSection | None = None) -> None:
        self._ended = True
        if self._view is not None:
            await self.apply(lambda old: finished(old, report))

    async def stop(self, reason: StopReason, report: ReportSection | None = None) -> None:
        self._ended = True
        if self._view is not None:
            if (
                report is None
                and self._view.state == "stopped"
                and self._view.banner == STOP_LINES[reason]
            ):
                return  # the decision update already showed this line: no second remount
            await self.apply(lambda old: stopped(old, reason, report))

    def report_for(self, state: Any, reason: StopReason | None) -> ReportSection:
        """The Report tab of a run end (``reason`` None: completed); recorded demo run aware."""
        return report_section(state, reason, self._demo)

    async def reshow(self) -> bool:
        """The "Show panel" button: send the CURRENT view again under a new key (same lock and
        failure handling as every update). False when there is nothing to show."""
        if self._view is None or not self._opened:
            return False
        await self.apply(lambda old: old)
        return True

    async def close(self) -> None:
        """Setup failed before the run: take the panel away again (it stays closed otherwise)."""
        self._ended = True
        if not self._opened:
            return
        try:
            await self._layer.close(f"{self._run_id}:close")
        except Exception:
            logger.exception("Closing the panel failed")

    # -- mechanics

    def _base(self, old: PanelView | None, idea: str) -> PanelView:
        return old if old is not None else start_view(idea, self._demo, self._developer)

    async def apply(self, change: Change) -> None:
        """Replace the view with ``change(view)`` and send it under a new key."""
        if self._send is None:
            self._send = asyncio.Lock()
        try:
            async with self._send:
                await self._respect_gap()
                await self._send_locked(change)
        except Exception:  # rendering must never break the run or a gate
            logger.exception("Updating the panel failed")

    def _stamp(self, new: PanelView, old: PanelView | None) -> PanelView:
        """Under the state lock: rev, the newest stepper, and ``select_rev`` (the Tabs key of the
        element). The key changes only when an artefact or the selected tab changed, so a stepper
        or banner update never throws the user's tab choice away."""
        update: dict[str, Any] = {"rev": self._rev}
        if self._phases is not None:
            update["phases"] = self._phases()
        if old is None:
            update["select_rev"] = new.select_rev
        elif (new.plan, new.verdict, new.experiment, new.selected) != (
            old.plan, old.verdict, old.experiment, old.selected
        ):  # fmt: skip
            update["select_rev"] = self._rev
        else:
            update["select_rev"] = old.select_rev
        return new.model_copy(update=update)

    async def _send_locked(self, change: Change) -> None:
        with self._state:
            new = change(self._view)  # type: ignore[arg-type]
            self._rev += 1
            new = self._stamp(new, self._view)
            self._view = new
            key = f"{self._run_id}:{self._rev}"
        try:
            await self._layer.show(new, key)
            self._opened = True
        finally:
            self._last_send = self._clock()

    def _gap_left(self) -> float:
        if self._last_send is None:
            return 0.0
        return self._min_gap - (self._clock() - self._last_send)

    async def _respect_gap(self) -> None:
        """Inside the send lock: wait until ``PANEL_MIN_GAP_S`` has passed since the last send.
        The view is built AFTER the wait, so a queued change always sends the newest state."""
        wait = self._gap_left()
        if wait > 0:
            await self._sleep(wait)

    def phases_changed(self) -> None:
        """The stepper changed (any thread). Coalesces: at most one send is scheduled; it reads
        the NEWEST stepper when it is sent, so changes during the gap are never queued one by
        one. It waits for the gap OUTSIDE the send lock, so a gate update is never held back
        behind it, and it sends nothing when a gate update already carried the same stepper."""
        if self._run is None or self._phases is None or self._ended:
            return
        with self._state:
            if self._phase_pending:
                return
            self._phase_pending = True
        try:
            self._run(self._schedule_flush())  # returns at once: the worker never waits for a gap
        except Exception:
            with self._state:
                self._phase_pending = False
            logger.exception("Updating the panel failed")

    async def _schedule_flush(self) -> None:
        self._flush_task = asyncio.get_running_loop().create_task(self._flush_phases())

    async def _flush_phases(self) -> None:
        try:
            while True:
                await self._respect_gap()  # no lock held
                if self._send is None:
                    self._send = asyncio.Lock()
                async with self._send:
                    if self._ended:
                        return  # the run ended or the panel was closed: never re-show it
                    if self._gap_left() > 0:
                        continue  # a gate update sent while we slept: wait for the new gap
                    with self._state:
                        self._phase_pending = False  # changes from now on schedule a new send
                        old = self._view
                    if old is None or self._phases is None or old.phases == self._phases():
                        return
                    await self._send_locked(lambda view: view)
                    return
        except Exception:
            with self._state:
                self._phase_pending = False
            logger.exception("Updating the panel failed")

    def apply_from_thread(self, change: Change) -> None:
        """Same as ``apply``, from a worker thread (through the injected ``run``)."""
        if self._run is None:
            return
        try:
            self._run(self.apply(change))
        except Exception:
            logger.exception("Updating the panel failed")
