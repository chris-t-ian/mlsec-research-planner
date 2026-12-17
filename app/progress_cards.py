"""Chainlit layer of the progress cards (user view): one collapsible step per stretch between
two decisions.

``CardController`` plays the two roles the ProgressSink already knows: the live status element
(``show``) and the milestone sender (``notify``). While a card runs it is open and shows done
lines plus the current activity; ``show`` with the waiting state closes it with the gate's
summary title, ``show`` with a final state closes it with the honest end title. Text copies are
nested steps of the card (``parent_id``); gate messages stay top-level below it.

Chainlit 2.12 facts this relies on (read from the frontend source, not guessed): a step is open
while ``default_open`` and collapses when it gets an ``end`` and ``auto_collapse`` is set; an
update replaces name, output and end of the same step id and keeps its child steps; messages
nested under a step are shown at the root, so text copies are nested STEPS.

Updates while running are coalesced (at most one per ``CARD_MIN_GAP_S``) and a failed update
never breaks the run.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Coroutine
from typing import Any, Protocol

import chainlit as cl
from chainlit.utils import utc_now
from progress_card import CardModel, CardView, EndKind, GateKind
from progress_render import DONE_STATE, RUNNING_STATE, STOPPED_STATE, WAITING_STATE

logger = logging.getLogger("app.planner")

CARD_MIN_GAP_S = 1.0
SHOW_PANEL_ACTION = "show_panel"
SHOW_PANEL_LABEL = "Show panel"

Notify = Callable[[str], Coroutine[Any, Any, None]]


class CardLayer(Protocol):
    """One card on screen (``ChainlitCardLayer`` in the app, a fake in tests)."""

    @property
    def card_id(self) -> str | None: ...

    async def show(self, view: CardView) -> None: ...

    async def drop_action(self) -> None: ...


class ChainlitCardLayer:
    """A single ``cl.Step``: sent with the first view, updated with every later one."""

    def __init__(self) -> None:
        self._step: cl.Step | None = None
        self._action: cl.Action | None = None

    @property
    def card_id(self) -> str | None:
        return self._step.id if self._step is not None else None

    async def show(self, view: CardView) -> None:
        step = self._step
        fresh = step is None
        if step is None:
            # default_open: readable while it runs; auto_collapse: closes when it ends
            step = self._step = cl.Step(
                name=view.title,
                type="tool",
                show_input=False,
                default_open=True,
                auto_collapse=True,
            )
            step.start = utc_now()
        step.name = view.title
        step.output = view.body
        step.end = None if view.running else utc_now()
        step.is_error = view.error
        if fresh:
            await step.send()
            await self._add_action(step.id)
        else:
            await step.update()

    async def _add_action(self, step_id: str) -> None:
        """ "Show panel" rides on the newest card (a step renders its actions inside its body,
        so it is reachable while the card runs). Never on a gate prompt."""
        try:
            self._action = cl.Action(name=SHOW_PANEL_ACTION, payload={}, label=SHOW_PANEL_LABEL)
            await self._action.send(for_id=step_id)
        except Exception:  # a missing button is clutter, never an error
            logger.exception("Adding the Show panel button failed")
            self._action = None

    async def drop_action(self) -> None:
        action, self._action = self._action, None
        if action is None:
            return
        try:
            await action.remove()
        except Exception:
            logger.exception("Removing the Show panel button failed")


class CardController:
    """Cards of one run. All coroutines run on the event loop; ``track`` may be called from any
    thread."""

    def __init__(
        self,
        factory: Callable[[], CardLayer] = ChainlitCardLayer,
        *,
        fallback: Notify | None = None,
        min_gap_s: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Coroutine[Any, Any, None]] = asyncio.sleep,
    ) -> None:
        self._factory = factory
        self._fallback = fallback  # a milestone after the run ended is a plain message
        self._gap = CARD_MIN_GAP_S if min_gap_s is None else min_gap_s
        self._clock = clock
        self._sleep = sleep
        self._model = CardModel()
        self._layer: CardLayer | None = None
        self._previous: CardLayer | None = None  # the newest closed card (carries the button)
        self._lock: asyncio.Lock | None = None
        self._last_send: float | None = None
        self._pending: asyncio.Task[None] | None = None
        self._gate = GateKind.PLAN
        self._end = EndKind.STOPPED
        self._finished = False

    # -- signals from the handler

    def set_gate(self, gate: GateKind) -> None:
        self._gate = gate

    def seed_max_rounds(self, value: Any) -> None:
        self._model.seed_max_rounds(value)

    def set_end(self, end: EndKind) -> None:
        self._end = end

    def track(self, kind: str, output: Any, metadata: dict[str, Any] | None) -> None:
        self._model.track(kind, output, metadata)

    async def parent_id(self) -> str | None:
        """The id of the open card (it is opened if none is), for the text copy steps."""
        try:
            async with self._guard():
                if self._finished:
                    return None
                await self._ensure()
                return self._layer.card_id if self._layer is not None else None
        except Exception:
            logger.exception("Opening the progress card failed")
            return None

    # -- StatusLayer

    @property
    def status(self) -> CardController:
        return self

    async def show(self, text: str, state: str, move: bool) -> None:
        async with self._guard():
            if state == RUNNING_STATE:
                if self._finished:
                    return
                self._model.activity(text)
                await self._refresh()
            elif state == WAITING_STATE:
                await self._close(self._model.gate_view(self._gate))
            elif state in (DONE_STATE, STOPPED_STATE):
                end = EndKind.COMPLETED if state == DONE_STATE else self._end
                await self._close(self._model.end_view(end))
                self._finished = True
                if self._previous is not None:  # the run-end message carries the button now
                    await self._previous.drop_action()
                    self._previous = None

    async def notify(self, text: str) -> None:
        if self._finished:
            if self._fallback is not None:
                await self._fallback(text)
            return
        async with self._guard():
            self._model.milestone(text)
            await self._refresh()

    # -- helpers

    def _guard(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def _ensure(self) -> None:
        if self._layer is None:
            if self._previous is not None:  # only the newest card carries "Show panel"
                await self._previous.drop_action()
                self._previous = None
            self._layer = self._factory()
            self._model.begin()
            try:
                await self._send(self._model.running_view())
            except Exception:
                self._layer = None  # never update() a step that was not sent
                raise

    async def _send(self, view: CardView) -> None:
        assert self._layer is not None
        try:
            await self._layer.show(view)
        finally:
            self._last_send = self._clock()

    async def _refresh(self) -> None:
        """A running update: sent at once for a new card or after the gap, else coalesced into
        one delayed send that carries the newest state."""
        try:
            if self._layer is None:
                await self._ensure()
                return
            wait = self._gap_left()
            if wait <= 0:
                await self._send(self._model.running_view())
            elif self._pending is None or self._pending.done():
                self._pending = asyncio.get_running_loop().create_task(self._later(wait))
        except Exception:
            logger.exception("Updating the progress card failed")

    def _gap_left(self) -> float:
        if self._last_send is None:
            return 0.0
        return self._gap - (self._clock() - self._last_send)

    async def _later(self, wait: float) -> None:
        try:
            await self._sleep(wait)
            async with self._guard():
                if self._layer is not None and not self._finished:  # not closed meanwhile
                    await self._send(self._model.running_view())
        except Exception:
            logger.exception("Updating the progress card failed")

    async def _close(self, view: CardView) -> None:
        pending, self._pending = self._pending, None
        if pending is not None and pending is not asyncio.current_task():
            pending.cancel()
        layer = self._layer
        self._layer = None
        try:
            if layer is not None:
                self._previous = layer
                await layer.show(view)
        except Exception:
            logger.exception("Closing the progress card failed")
        finally:
            self._model.reset()
            self._last_send = None
