"""Card state of the chat progress (pure: no chainlit, no plotly).

One progress card covers the stretch between two decisions. While it runs it shows done lines
and the current activity; at a gate it closes with a one-line summary title; at the end of the
run it closes with an honest title ("Report ready", "Stopped", "Timed out", "Something went
wrong"). Titles are built from fixed words and typed counts only and pass ``avatar_safe``
(Chainlit's avatar route accepts letters, digits, space, ``.``, ``_`` and ``-``). The search
card title carries no verdict.

``CardModel`` is thread-safe: ``track`` is called from the core's worker threads, the rest from
the event loop.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from panel_model import StopReason
from progress_model import GATE_DECIDED, avatar_safe

PLAN_READY = "Plan ready"
EXPERIMENT_READY = "Experiment plan ready"
REPORT_READY = "Report ready"
STOPPED_TITLE = "Stopped"
TIMED_OUT_TITLE = "Timed out"
ERROR_TITLE = "Something went wrong"
WORKING_TITLE = "Working on the run"
WORKING_TEXT = "Working on the run."  # the sink's fallback activity (progress_render.WORKING)
SEARCH_TITLE = "Literature search"
DESIGN_TITLE = "Experiment design"
SEARCH_AND_DESIGN_TITLE = "Literature search and experiment design"

DONE_MARK = "done"
NOW_MARK = "now"
UNFINISHED_MARK = "not finished"
MAX_COUNT = 99
EPHEMERAL = frozenset({GATE_DECIDED, WORKING_TEXT})  # shown as "now", never a done line
NO_STEPS = "no steps were reported"


class GateKind(StrEnum):
    PLAN = "plan"  # Gate 1 without a verdict
    VERDICT = "verdict"  # Gate 1 after the verdict
    EXPERIMENT = "experiment"  # Gate 2


class EndKind(StrEnum):
    COMPLETED = "completed"
    STOPPED = "stopped"
    TIMEOUT = "timeout"
    ERROR = "error"


def end_kind_for(reason: StopReason | None) -> EndKind:
    """The honest end of a card from the reason a run ended (None: it completed)."""
    if reason is None:
        return EndKind.COMPLETED
    if reason == StopReason.TIMEOUT:
        return EndKind.TIMEOUT
    if reason in (StopReason.ERROR, StopReason.FAILED, StopReason.SETUP):
        return EndKind.ERROR
    return EndKind.STOPPED


@dataclass(frozen=True)
class CardView:
    title: str
    body: str
    running: bool
    error: bool = False


_SEARCH = re.compile(r"^Searching literature: round (\d{1,3})(?: of (\d{1,3}))?(?:, worker .*)?$")


def _valid_rounds(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 99


def _count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 0 <= value <= MAX_COUNT * 10_000 else None


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _stage(text: str) -> str:
    """The stable part of an activity text: "Searching literature: round 2" -> the part before
    the colon, so round and worker changes do not make a new line."""
    return text.split(":", 1)[0].strip()


class CardModel:
    """The card of the current stretch. ``open`` is False between a gate and the next event."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seed: int | None = None  # the configured round limit, for "round 1 of 3"
        self._reset()

    def seed_max_rounds(self, value: Any) -> None:
        with self._lock:
            if _valid_rounds(value):
                self._seed = self._max_rounds = value

    def _reset(self) -> None:
        self._open = False
        self._lines: list[str] = []  # done lines and milestones, in order
        self._current: str | None = None  # the activity text shown as "now"
        self._rounds = 0
        self._papers: int | None = None
        self._critics = 0
        self._searched = False
        self._max_rounds: int | None = self._seed

    @property
    def is_open(self) -> bool:
        with self._lock:
            return self._open

    def begin(self) -> None:
        with self._lock:
            self._open = True

    # -- feed

    def track(self, kind: str, output: Any, metadata: dict[str, Any] | None) -> None:
        """Counters for the summary title (typed values only, any thread)."""
        with self._lock:
            if kind == "literature_round":
                self._rounds += 1
                self._searched = True
                top = metadata.get("max_rounds") if isinstance(metadata, dict) else None
                if _valid_rounds(top):
                    self._max_rounds = top
            elif kind == "merge" and isinstance(output, dict):
                papers = _count(output.get("papers"))
                if papers is not None:
                    self._papers = papers
            elif kind == "critic":
                self._critics += 1

    def activity(self, text: str) -> None:
        """The current activity; when its stage changes the previous stage becomes a done line."""
        with self._lock:
            self._open = True
            if self._current is not None and _stage(self._current) != _stage(text):
                self._finish_stage()
            self._current = self._display(text)

    def milestone(self, text: str) -> None:
        """A milestone line. The running stage is finished first, so the lines keep their order."""
        with self._lock:
            self._open = True
            self._finish_stage()
            self._lines.append(text)

    def _finish_stage(self) -> None:
        if self._current is not None and self._current not in EPHEMERAL:
            stage = _stage(self._current)
            if stage not in self._lines:  # a repeated stage (each search round) is one line
                self._lines.append(stage)
        self._current = None

    # -- views

    def running_view(self) -> CardView:
        with self._lock:
            title = (self._current or WORKING_TITLE).replace(": ", " - ")
            return CardView(avatar_safe(title), self._body(now=self._current), running=True)

    def gate_view(self, gate: GateKind) -> CardView:
        """The closed card at a gate: the summary title; the current stage is done."""
        with self._lock:
            title = self._gate_title(gate)
            self._finish_stage()
            return CardView(title, self._body(), running=False)

    def end_view(self, end: EndKind) -> CardView:
        """The closed card at the run end. Only COMPLETED counts the open stage as done."""
        with self._lock:
            title, error = {
                EndKind.COMPLETED: (REPORT_READY, False),
                EndKind.STOPPED: (STOPPED_TITLE, True),  # as the old Status row: marked
                EndKind.TIMEOUT: (TIMED_OUT_TITLE, True),
                EndKind.ERROR: (ERROR_TITLE, True),
            }[end]
            if end == EndKind.COMPLETED:
                self._finish_stage()
                body = self._body()
            else:
                body = self._body(unfinished=self._current)
            return CardView(avatar_safe(title), body, running=False, error=error)

    def reset(self) -> None:
        with self._lock:
            self._reset()

    # -- helpers (lock held)

    def _display(self, text: str) -> str:
        """The user-view activity: no worker id, the round total when it is known."""
        match = _SEARCH.match(text)
        if match is None:
            return text
        total = match.group(2) or (str(self._max_rounds) if self._max_rounds else None)
        return f"Searching literature: round {match.group(1)}" + (f" of {total}" if total else "")

    def _gate_title(self, gate: GateKind) -> str:
        counts: list[str] = []
        if self._rounds:
            counts.append(_plural(self._rounds, "round"))
            if self._papers is not None:
                counts.append(_plural(self._papers, "paper"))
        if gate == GateKind.PLAN:
            return PLAN_READY
        if gate == GateKind.VERDICT:
            return avatar_safe(" - ".join([SEARCH_TITLE, *counts]))
        parts = [SEARCH_AND_DESIGN_TITLE if self._searched else DESIGN_TITLE, *counts]
        if self._critics:
            parts.append(f"critic {_plural(self._critics, 'round')}")
        if len(parts) == 1 and not self._searched:
            return EXPERIMENT_READY
        return avatar_safe(" - ".join(parts))

    def _body(self, now: str | None = None, unfinished: str | None = None) -> str:
        lines = [f"- {DONE_MARK}: {line}" for line in self._lines]
        if unfinished:
            lines.append(f"- {UNFINISHED_MARK}: {_stage(unfinished)}")
        if now:
            lines.append(f"- {NOW_MARK}: {now}")
        return "\n".join(lines) or f"- {NO_STEPS}"
