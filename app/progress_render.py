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

import logging
import threading
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any, Protocol

import chainlit as cl
from demo_mode import STEP_MISS_LINE
from progress_model import (
    GROUP_LITERATURE,
    GROUP_NAMES,
    finish_lines,
    start_lines,
    step_info,
    tool_view,
)

from mlsec_planner.events import FAILURE_KEY, FAILURE_REPLAY_MISS

logger = logging.getLogger("app.planner")

WAITING = "Waiting for your decision."
STOPPED = "Stopped before it finished."

Run = Callable[[Coroutine[Any, Any, None]], Any]


class StepLayer(Protocol):
    """What the sink needs from the UI (``ChainlitLayer`` in the app, a fake in tests)."""

    async def open(self, key: str, name: str, parent: str | None, lines: list[str]) -> None: ...

    async def close(self, key: str, lines: list[str], error: bool = False) -> None: ...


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

    async def close(self, key: str, lines: list[str], error: bool = False) -> None:
        step = self._steps.pop(key, None)
        if step is None:
            return
        step.output = "\n".join(lines)
        step.is_error = error
        await step.update()


@dataclass
class _Open:
    step_id: str
    key: str
    lines: list[str]


class ProgressSink:
    """EventSink for one run; no state is shared with other runs or sessions."""

    def __init__(self, layer: StepLayer, run: Run) -> None:
        self._layer = layer
        self._run = run
        self._lock = threading.Lock()  # bookkeeping only, never held while waiting for the UI
        self._send_lock = threading.Lock()  # keeps parent-before-child order across threads
        self._open: list[_Open] = []
        self._counter = 0
        self._local = threading.local()  # step key of the worker running in this thread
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
        info = step_info(step_id)
        with self._send_lock:
            parent = self._ensure_group(info.parent)
            lines = start_lines(step_id, input)
            key = self._start(step_id, lines)
            self._send(self._layer.open(key, info.name, parent, lines))
        if info.key == "literature_worker":
            self._local.worker = key

    def step_finished(
        self, step_id: str, output: Any, metadata: dict[str, Any] | None = None
    ) -> None:
        info = step_info(step_id)
        lines = finish_lines(step_id, output, metadata)
        miss = isinstance(metadata, dict) and metadata.get(FAILURE_KEY) == FAILURE_REPLAY_MISS
        if miss:
            self._replay_miss = True
            if info.key and info.key != "literature_worker" and self._miss_step is None:
                self._miss_step = info.key
            lines.append(STEP_MISS_LINE)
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
                self._send(self._layer.open(key, info.name, parent, lines))
                self._send(self._layer.close(key, lines, error=miss))
            if info.key == "literature_worker":
                self._local.worker = None
            if info.key == "literature_round" and not _another_round(output):
                self._close_group()

    def tool_result(self, name: str, args: dict[str, Any], result: Any) -> None:
        view = tool_view(name, args, result)
        parent = getattr(self._local, "worker", None)
        key = self._next_key("tool")
        with self._send_lock:
            self._send(self._layer.open(key, view.name, parent, view.lines))
            self._send(self._layer.close(key, view.lines, error=view.failed))

    def token(self, text: str) -> None:
        pass

    def answer_ready(self, answer: Any, verifying: bool) -> None:
        pass

    # -- loop side (async, called from the chat handler)

    async def suspend(self) -> None:
        """Close every open step before a gate UI is shown (the gate step is complete)."""
        await self._close_all(WAITING)

    async def close_all(self) -> None:
        """End of the run: whatever is still open did not finish."""
        await self._close_all(STOPPED)

    async def _close_all(self, note: str) -> None:
        with self._lock:
            pending, self._open = list(reversed(self._open)), []
        for entry in pending:
            try:
                await self._layer.close(entry.key, [*entry.lines, note])
            except Exception:
                logger.exception("Closing a progress step failed")

    # -- helpers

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
            self._send(self._layer.open(key, GROUP_NAMES[group], None, []))
        return key

    def _close_group(self) -> None:
        with self._lock:
            entry = next((e for e in self._open if e.step_id == GROUP_LITERATURE), None)
            if entry is not None:
                self._open.remove(entry)
        if entry is not None:
            self._send(self._layer.close(entry.key, entry.lines))

    def _send(self, coro: Coroutine[Any, Any, None]) -> None:
        try:
            self._run(coro)
        except Exception:  # rendering must never break the run
            logger.exception("Rendering a progress event failed")


def _another_round(output: Any) -> bool:
    return bool(isinstance(output, dict) and output.get("another_round"))
