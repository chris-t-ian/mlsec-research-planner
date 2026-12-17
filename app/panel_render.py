"""Chainlit layer of the research workspace panel.

``PanelLayer`` is what the controller needs from the UI (``ChainlitPanel`` in the app, a fake
in tests). ``PanelController`` holds the current ``PanelView`` of one run, replaces it atomically
under a lock and sends every update with a NEW element key (``f"{run_id}:{rev}"``) and the SAME
element id: a new key reopens the sidebar, and every update remounts the element (spike K1), so
the controller is only called at run start, at the gates and at the run end.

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
from gate1_model import Gate1View
from panel_model import (
    STOP_LINES,
    PanelView,
    StopReason,
    decided,
    finished,
    start_view,
    stopped,
    with_gate1,
    with_gate2,
)

from mlsec_planner.contracts import NoveltyAssessment

logger = logging.getLogger("app.panel")

PANEL_TITLE = "Research workspace"
ELEMENT_NAME = "ResearchPanel"
PANEL_ELEMENT_ID = "research-panel"  # one side element per session, shared by every run

# Minimum time between two consecutive ``set_elements`` calls of one run. Every call closes and
# reopens the sidebar (spike K1); a second call that arrives during that animation leaves the
# sidebar closed (browser evidence: Gate 2 right after "Design anyway", replayed designer and
# critic answer within about a second). The controller waits inside its send lock until this
# gap has passed since the previous send finished, so the newest view is the one sent.
PANEL_MIN_GAP_S = 1.2

Run = Callable[[Coroutine[Any, Any, None]], Any]
Change = Callable[[PanelView], PanelView]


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
        min_gap_s: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Coroutine[Any, Any, None]] = asyncio.sleep,
    ) -> None:
        self._layer = layer
        self._run_id = run_id
        self._run = run  # hands a coroutine to the event loop from a worker thread
        self._demo = demo
        self._developer = developer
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

    # -- the states of spec section 8 (rows 2, 4, 8, 10, 12, 13, 14)

    async def start(self, idea: str) -> None:
        await self.apply(lambda _old: start_view(idea, demo=self._demo))

    async def gate1(self, gate: Gate1View) -> None:
        await self.apply(lambda old: with_gate1(self._base(old, gate.idea), gate))

    async def gate2(self, card: ExperimentCard, assessment: NoveltyAssessment) -> None:
        developer = self._developer
        await self.apply(lambda old: with_gate2(self._base(old, ""), card, assessment, developer))

    async def decided(self, banner: str, restart_idea: str | None = None) -> None:
        """One update right after a gate decision (a fixed banner, see ``panel_model.decided``)."""
        if self._view is not None:
            await self.apply(lambda old: decided(old, banner, restart_idea))

    async def finish(self) -> None:
        if self._view is not None:
            await self.apply(finished)

    async def stop(self, reason: StopReason) -> None:
        if self._view is not None:
            if self._view.state == "stopped" and self._view.banner == STOP_LINES[reason]:
                return  # the decision update already showed this line: no second remount
            await self.apply(lambda old: stopped(old, reason))

    async def reshow(self) -> bool:
        """The "Show panel" button: send the CURRENT view again under a new key (same lock and
        failure handling as every update). False when there is nothing to show."""
        if self._view is None or not self._opened:
            return False
        await self.apply(lambda old: old)
        return True

    async def close(self) -> None:
        """Setup failed before the run: take the panel away again (it stays closed otherwise)."""
        if not self._opened:
            return
        try:
            await self._layer.close(f"{self._run_id}:close")
        except Exception:
            logger.exception("Closing the panel failed")

    # -- mechanics

    def _base(self, old: PanelView | None, idea: str) -> PanelView:
        return old if old is not None else start_view(idea, demo=self._demo)

    async def apply(self, change: Change) -> None:
        """Replace the view with ``change(view)`` and send it under a new key."""
        if self._send is None:
            self._send = asyncio.Lock()
        try:
            async with self._send:
                await self._respect_gap()
                with self._state:
                    new = change(self._view)  # type: ignore[arg-type]
                    self._rev += 1
                    new = new.model_copy(update={"rev": self._rev})
                    self._view = new
                    key = f"{self._run_id}:{self._rev}"
                try:
                    await self._layer.show(new, key)
                    self._opened = True
                finally:
                    self._last_send = self._clock()
        except Exception:  # rendering must never break the run or a gate
            logger.exception("Updating the panel failed")

    async def _respect_gap(self) -> None:
        """Inside the send lock: wait until ``PANEL_MIN_GAP_S`` has passed since the last send.
        The view is built AFTER the wait, so a queued change always sends the newest state."""
        if self._last_send is None:
            return
        wait = self._min_gap - (self._clock() - self._last_send)
        if wait > 0:
            await self._sleep(wait)

    def apply_from_thread(self, change: Change) -> None:
        """Same as ``apply``, from a worker thread (through the injected ``run``)."""
        if self._run is None:
            return
        try:
            self._run(self.apply(change))
        except Exception:
            logger.exception("Updating the panel failed")
