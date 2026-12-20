"""Chainlit layer of the planner progress: one ``cl.Step`` per core step.

``ProgressSink`` is the EventSink of one planner run. Core calls it from worker threads
(parallel literature workers included), so every UI update is a coroutine handed to
``run`` (``cl.run_sync`` in the app). What is shown comes from progress_model only.

Pairing: step_started opens a step, step_finished closes the latest open step with that id;
a finish without a start (merge, judge context) is shown as one closed step. Workers, their
tool calls, the merge and the round decision sit under one "Literature search" step. Steps
still open at a gate (``suspend``) or at the end of the run (``close_all``) are closed.
"""

from __future__ import annotations

import contextvars
import logging
import threading
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any, Protocol

import chainlit as cl
from chainlit.utils import utc_now
from demo_mode import STEP_MISS_LINE
from milestones import search_finished, verdict_line
from progress_model import (
    GATE_DECIDED,
    GROUP_LITERATURE,
    GROUP_NAMES,
    activity_text,
    avatar_safe,
    finish_lines,
    judge_head,
    literature_summary,
    start_lines,
    step_info,
    tool_view,
)

from mlsec_planner.events import FAILURE_KEY, FAILURE_REPLAY_MISS

logger = logging.getLogger("app.planner")

WAITING = "Waiting for your decision."
STOPPED = "Stopped before it finished."
FINISHED = "Finished."
WORKING = "Working on the run."

RUNNING_STATE = "running"
WAITING_STATE = "waiting"
DONE_STATE = "done"
STOPPED_STATE = "stopped"

Run = Callable[[Coroutine[Any, Any, None]], Any]
Notify = Callable[[str], Coroutine[Any, Any, None]]
Before = Callable[[], Coroutine[Any, Any, None]]
PhaseFeed = Callable[[str, str, Any, dict[str, Any] | None], None]


class StepLayer(Protocol):
    """What the sink needs from the UI (``ChainlitLayer`` in the app, a fake in tests)."""

    async def open(self, key: str, name: str, parent: str | None, lines: list[str]) -> None: ...

    async def close(
        self, key: str, lines: list[str], error: bool = False, title: str | None = None
    ) -> None: ...


class StatusLayer(Protocol):
    """The one live status element at the bottom of the chat."""

    async def show(self, text: str, state: str, move: bool) -> None: ...


class ChainlitStatus:
    """A single ``Status`` step. While running it has a start and no end (Chainlit shows it
    as running); at a gate or at the end it gets an end. ``move`` (or a change from a
    non-running to the running state) removes it and sends it again, so it is the last row."""

    def __init__(self) -> None:
        self._step: cl.Step | None = None
        self._state: str | None = None

    async def show(self, text: str, state: str, move: bool) -> None:
        running = state == RUNNING_STATE
        move = move or (running and self._state != RUNNING_STATE)
        step = self._step
        if step is not None and move:
            try:
                await step.remove()
            except Exception:
                logger.exception("Removing the status step failed")
            step = self._step = None
        fresh = step is None
        if step is None:
            # default_open: the activity text (the step output) is readable without expanding
            step = self._step = cl.Step(
                name="Status", type="tool", show_input=False, default_open=True
            )
            step.start = utc_now()
        step.output = text
        step.end = None if running else utc_now()
        step.is_error = state == STOPPED_STATE
        self._state = state
        if fresh:
            await step.send()
        else:
            await step.update()


class ChainlitLayer:
    def __init__(self) -> None:
        self._steps: dict[str, cl.Step] = {}

    async def open(self, key: str, name: str, parent: str | None, lines: list[str]) -> None:
        parent_step = self._steps.get(parent) if parent else None
        step = cl.Step(
            name=name,
            type="tool",
            parent_id=parent_step.id if parent_step is not None else None,
            show_input=False,
        )
        step.output = "\n".join(lines)
        self._steps[key] = step
        await step.send()

    async def close(
        self, key: str, lines: list[str], error: bool = False, title: str | None = None
    ) -> None:
        step = self._steps.pop(key, None)
        if step is None:
            return
        if title:
            step.name = title
        step.output = "\n".join(lines)
        step.is_error = error
        await step.update()


class QuietLayer:
    """User view: no step rows. The sink keeps its bookkeeping, the live status row and the
    milestones; the steps themselves are only shown in the developer view."""

    async def open(self, key: str, name: str, parent: str | None, lines: list[str]) -> None:
        return None

    async def close(
        self, key: str, lines: list[str], error: bool = False, title: str | None = None
    ) -> None:
        return None


@dataclass
class _Open:
    step_id: str
    key: str
    lines: list[str]


class ProgressSink:
    """EventSink for one run; no state is shared with other runs or sessions."""

    def __init__(
        self,
        layer: StepLayer,
        run: Run,
        status: StatusLayer | None = None,
        notify: Notify | None = None,
        phase: PhaseFeed | None = None,
        cards: Any = None,
    ) -> None:
        self._layer = layer
        self._cards = cards  # user view: the card controller (also the status and notify)
        self._phase = phase  # (event, step id, input or output, metadata) -> the live stepper
        self._run = run
        self._status = status
        self._notify = notify  # sends one milestone line to the chat
        self._verdict_head: str | None = None  # from the judge step (typed, whitelisted)
        self._verdict_said = False
        self._status_text = ""
        self._status_state = RUNNING_STATE
        self._rounds_done = 0
        self._max_rounds: int | None = None
        self._papers: int | None = None
        self._shown = False  # a status row was sent (nothing to finalise otherwise)
        self._closed = False  # close_all ran: the status is final and never runs again
        self._wrote = False  # the writer step finished: the run reached its end
        # Set by the handler from the final state's status: only COMPLETED is "Finished." (the
        # writer also runs for a run stopped at a gate). None: fall back to the writer step.
        self.completed: bool | None = None
        self._lock = threading.Lock()  # bookkeeping only, never held while waiting for the UI
        self._send_lock = threading.Lock()  # keeps parent-before-child order across threads
        self._open: list[_Open] = []
        self._counter = 0
        # step key of the worker running in this thread (and in the threads it starts: a
        # ContextVar is copied into executor threads, a threading.local is not)
        self._worker: contextvars.ContextVar[str | None] = contextvars.ContextVar(
            "progress_worker", default=None
        )
        self._miss_step: str | None = None  # kind of the first non-worker step that missed
        self._replay_miss = False  # per run: a step finished with failure == replay_miss

    @property
    def replay_miss_step(self) -> str | None:
        return self._miss_step

    @property
    def replay_miss_seen(self) -> bool:
        return self._replay_miss

    # -- EventSink (any thread)

    def step_started(self, step_id: str, name: str, input: Any) -> None:
        self._feed_phase("started", step_id, input, None)
        info = step_info(step_id)
        with self._send_lock:
            parent = self._ensure_group(info.parent)
            lines = start_lines(step_id, input)
            key = self._start(step_id, lines)
            text = activity_text(
                step_id, round_no=self._rounds_done + 1, max_rounds=self._max_rounds
            )
            if text is not None:
                self._status_text, self._status_state = text, RUNNING_STATE
            self._send(self._layer.open(key, avatar_safe(info.name), parent, lines))
            self._status_after(parent)
            if info.key == "designer" and self._verdict_head:
                self._milestone_verdict(self._verdict_head)
        if info.key == "literature_worker":
            self._worker.set(key)

    def step_finished(
        self, step_id: str, output: Any, metadata: dict[str, Any] | None = None
    ) -> None:
        self._feed_phase("finished", step_id, output, metadata)
        info = step_info(step_id)
        lines = finish_lines(step_id, output, metadata)
        miss = isinstance(metadata, dict) and metadata.get(FAILURE_KEY) == FAILURE_REPLAY_MISS
        if miss:
            self._replay_miss = True
            if info.key and info.key != "literature_worker" and self._miss_step is None:
                self._miss_step = info.key
            lines.append(STEP_MISS_LINE)
        self._track(info.key, output, metadata)
        with self._send_lock:
            with self._lock:
                entry = next((e for e in reversed(self._open) if e.step_id == step_id), None)
                if entry is not None:
                    self._open.remove(entry)
            if entry is not None:
                self._send(self._layer.close(entry.key, entry.lines + lines, error=miss))
            else:  # finished without a start event: show it as one closed step
                parent = self._ensure_group(info.parent)
                key = self._next_key(step_id)
                text = activity_text(step_id)
                if text is not None:
                    self._status_text, self._status_state = text, RUNNING_STATE
                self._send(self._layer.open(key, avatar_safe(info.name), parent, lines))
                self._send(self._layer.close(key, lines, error=miss))
                self._status_after(parent)
            if info.key in ("gate1", "gate2"):
                self._status_text, self._status_state = GATE_DECIDED, RUNNING_STATE
                self._status_after(None)
            if info.key == "literature_worker":
                self._worker.set(None)
            if info.key == "literature_round" and not _another_round(output):
                self._close_group()
                self._milestone(search_finished(self._rounds_done, self._papers))

    def _feed_phase(self, kind: str, step_id: str, payload: Any, meta: Any) -> None:
        if self._phase is None:
            return
        try:
            self._phase(kind, step_id, payload, meta if isinstance(meta, dict) else None)
        except Exception:  # the stepper never breaks the run
            logger.exception("Updating the stepper failed")

    def tool_result(self, name: str, args: dict[str, Any], result: Any) -> None:
        view = tool_view(name, args, result)
        key = self._next_key("tool")
        with self._send_lock:
            parent = self._tool_parent()
            self._send(self._layer.open(key, avatar_safe(view.name), parent, view.lines))
            self._send(self._layer.close(key, view.lines, error=view.failed))
            self._status_after(parent)

    def preparing(self, text: str) -> None:
        """The status while the run's tools are built, before the first step (any thread), so
        the chat shows activity at once. The first step's activity text replaces it."""
        if self._closed:
            return
        with self._send_lock:
            self._status_text, self._status_state = text, RUNNING_STATE
            self._status_after(None)

    def token(self, text: str) -> None:
        pass

    def answer_ready(self, answer: Any, verifying: bool) -> None:
        pass

    # -- loop side (async, called from the chat handler)

    async def suspend(self, before: Before | None = None) -> None:
        """Close every open step before a gate UI is shown (the gate step is complete).
        ``before`` shows what belongs above the status row (the text copies); the status row
        then moves below it, so the gate message is directly under "Waiting"."""
        await self._close_all(WAITING)
        if before is not None:
            try:
                await before()
            except Exception:
                logger.exception("Showing the gate content failed")
        await self._show(WAITING, WAITING_STATE, move=True)

    async def say(self, text: str) -> None:
        """One milestone line from the handler side (after a gate decision, at the end)."""
        if self._notify is None:
            return
        try:
            await self._notify(text)
        except Exception:
            logger.exception("Sending a milestone failed")

    async def say_verdict(self, head: str) -> None:
        """The verdict milestone, once per run: ``head`` comes from the assessment label."""
        with self._lock:
            if self._verdict_said:
                return
            self._verdict_said = True
        await self.say(verdict_line(head))

    async def close_all(self) -> None:
        """End of the run: whatever is still open did not finish."""
        await self._close_all(STOPPED)
        self._closed = True
        if not self._shown:  # the run never started (rejected idea, setup error)
            return
        finished = self._wrote if self.completed is None else self.completed
        done = finished and not self._replay_miss
        await self._show(FINISHED if done else STOPPED, DONE_STATE if done else STOPPED_STATE, True)

    async def _close_all(self, note: str) -> None:
        with self._lock:
            pending, self._open = list(reversed(self._open)), []
        for entry in pending:
            try:
                await self._layer.close(entry.key, [*entry.lines, note])
            except Exception:
                logger.exception("Closing a progress step failed")

    # -- helpers

    def _track(self, kind: str, output: Any, metadata: dict[str, Any] | None) -> None:
        """Counters for the group title and the status line (typed values only)."""
        if self._cards is not None:
            try:
                self._cards.track(kind, output, metadata)
            except Exception:  # the card title never breaks the run
                logger.exception("Counting for the progress card failed")
        if kind == "literature_round":
            self._rounds_done += 1
            top = metadata.get("max_rounds") if isinstance(metadata, dict) else None
            if isinstance(top, int) and not isinstance(top, bool) and 1 <= top <= 99:
                self._max_rounds = top
        elif kind == "merge" and isinstance(output, dict):
            n = output.get("papers")
            if isinstance(n, int) and not isinstance(n, bool) and n >= 0:
                self._papers = n
        elif kind == "judge":
            self._verdict_head = judge_head(output) or self._verdict_head
        elif kind == "writer":
            self._wrote = True

    def _milestone(self, text: str) -> None:
        """A milestone from an event thread (under the send lock): the message, then the live
        status row moves below it again."""
        if self._notify is None or self._closed:
            return
        self._send(self._notify(text))
        if self._shown and self._status is not None:
            self._send(self._status.show(self._status_text, self._status_state, True))

    def _milestone_verdict(self, head: str) -> None:
        with self._lock:
            if self._verdict_said:
                return
            self._verdict_said = True
        self._milestone(verdict_line(head))

    def _tool_parent(self) -> str | None:
        """The worker of this thread; else the only open worker; else the literature group."""
        key = self._worker.get()
        if key is not None:
            return key
        with self._lock:
            workers = [e.key for e in self._open if e.step_id.startswith("literature_worker")]
            if len(workers) == 1:
                return workers[0]
        return self._group_key()

    def _status_after(self, parent: str | None) -> None:
        """Send the status after a row was added; a new top-level row moves it to the bottom."""
        if self._closed:
            return
        self._shown = True
        if self._status_state != RUNNING_STATE:  # work resumed after a gate
            self._status_state = RUNNING_STATE
            self._status_text = ""
        if not self._status_text:
            self._status_text = WORKING
        if self._status is not None:
            self._send(self._status.show(self._status_text, self._status_state, parent is None))

    async def _show(self, text: str, state: str, move: bool) -> None:
        self._shown = True
        self._status_text, self._status_state = text, state
        if self._status is None:
            return
        try:
            await self._status.show(text, state, move)
        except Exception:
            logger.exception("Updating the status failed")

    def _next_key(self, step_id: str) -> str:
        with self._lock:
            self._counter += 1
            return f"{step_id}#{self._counter}"

    def _start(self, step_id: str, lines: list[str]) -> str:
        key = self._next_key(step_id)
        with self._lock:
            self._open.append(_Open(step_id, key, lines))
        return key

    def _group_key(self) -> str | None:
        with self._lock:
            return next((e.key for e in self._open if e.step_id == GROUP_LITERATURE), None)

    def _ensure_group(self, group: str | None) -> str | None:
        if group is None:
            return None
        key = self._group_key()
        if key is None:
            key = self._start(group, [])
            self._send(self._layer.open(key, avatar_safe(GROUP_NAMES[group]), None, []))
        return key

    def _close_group(self) -> None:
        with self._lock:
            entry = next((e for e in self._open if e.step_id == GROUP_LITERATURE), None)
            if entry is not None:
                self._open.remove(entry)
        if entry is not None:
            title = literature_summary(self._rounds_done, self._papers)
            self._send(self._layer.close(entry.key, entry.lines, title=title))

    def _send(self, coro: Coroutine[Any, Any, None]) -> None:
        try:
            self._run(coro)
        except Exception:  # rendering must never break the run
            logger.exception("Rendering a progress event failed")


def _another_round(output: Any) -> bool:
    return bool(isinstance(output, dict) and output.get("another_round"))
