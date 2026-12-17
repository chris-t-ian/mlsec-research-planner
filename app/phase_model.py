"""Phase model of the live stepper (pure: no chainlit, no plotly).

``PHASES`` is the fixed phase table of the spec (section 6): key and label. ``PhaseTracker``
consumes the core events through the ProgressSink phase callback (``kind`` is ``"started"`` or
``"finished"``, then step id, payload, metadata) and the gate and run signals of the handler, and
returns the phase list ``[{key, label, status, note}]``. Status is ``pending | running | waiting |
done | stopped``. Notes are typed: "round 2 of 3", "3 rounds, 27 papers", "refinement 1 of 2",
"revision 1 of 2". Nothing here reads free text: only step kinds, ints and enum values.

``budget_guard`` (and every unknown step) changes no phase. The tracker is thread-safe: events
come from worker threads, signals from the event loop.
"""

from __future__ import annotations

import threading
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from mlsec_planner.contracts import MAX_PIVOTS

PhaseStatus = Literal["pending", "running", "waiting", "done", "stopped"]

PHASES: tuple[tuple[str, str], ...] = (
    ("plan", "Plan"),
    ("search", "Literature search"),
    ("verdict", "Verdict"),
    ("design", "Experiment design"),
    ("review", "Your review"),
    ("report", "Report"),
)
_ORDER = [k for k, _ in PHASES]
_LABEL = dict(PHASES)

# core step kind -> phase key (gate1 and gate2 come through the handler signals instead)
_KIND_PHASE: dict[str, str] = {
    "planner": "plan",
    "literature_worker": "search",
    "merge": "search",
    "literature_round": "search",
    "build_judge_context": "verdict",
    "judge": "verdict",
    "targeted_search": "verdict",
    "judge_second_pass": "verdict",
    "designer": "design",
    "critic": "design",
    "writer": "report",
}

MAX_COUNT = 99


class PhaseItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    label: str
    status: PhaseStatus = "pending"
    note: str | None = None


def _count(value: Any, low: int = 0, high: int = MAX_COUNT) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if low <= value <= high else None


def _kind(step_id: Any) -> str:
    return str(step_id).partition(":")[0]


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def initial_phases() -> tuple[PhaseItem, ...]:
    return tuple(PhaseItem(key=k, label=label) for k, label in PHASES)


class PhaseTracker:
    """State of the stepper of ONE run."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._status: dict[str, PhaseStatus] = dict.fromkeys(_ORDER, "pending")
        self._note: dict[str, str | None] = dict.fromkeys(_ORDER, None)
        self._rounds = 0
        self._seed_rounds: int | None = None  # typed setting, known before the first round ends
        self._max_rounds: int | None = None
        self._papers: int | None = None
        self._revision: tuple[int, int] | None = None  # (n, total) while a revision runs

    def seed_max_rounds(self, value: Any) -> None:
        """The configured number of literature rounds (typed setting): the note is "round r of m"
        from round 1 on; the ``max_rounds`` of a finished round overrides it."""
        with self._lock:
            self._seed_rounds = _count(value, 1, 9)
            self._max_rounds = self._seed_rounds

    # -- reading

    def snapshot(self) -> tuple[PhaseItem, ...]:
        with self._lock:
            return self._items()

    def _items(self) -> tuple[PhaseItem, ...]:
        return tuple(
            PhaseItem(key=k, label=_LABEL[k], status=self._status[k], note=self._note[k])
            for k in _ORDER
        )

    # -- events (any thread); True when the stepper changed

    def feed(self, kind: str, step_id: str, payload: Any = None, metadata: Any = None) -> bool:
        """``kind`` is "started" (``payload`` = step input) or "finished" (``payload`` = output)."""
        step = _kind(step_id)
        phase = _KIND_PHASE.get(step)
        if phase is None or kind not in ("started", "finished"):
            return False  # gate1, gate2, budget_guard, unknown: no phase of their own
        meta = metadata if isinstance(metadata, dict) else {}
        with self._lock:
            before = self._items()
            if kind == "started":
                self._started(step, phase, payload)
            else:
                self._finished(step, phase, payload, meta)
            return self._items() != before

    def _started(self, step: str, phase: str, payload: Any) -> None:
        if step == "planner":
            pivot = _count(payload.get("pivot"), 0, 9) if isinstance(payload, dict) else None
            self._new_plan(pivot or 0)
            return
        if step == "writer" and any(s == "stopped" for s in self._status.values()):
            return  # the writer of a stopped run: nothing to report
        self._enter(phase)
        if step == "literature_worker":
            self._note["search"] = self._round_note()
        elif step in ("designer", "critic") and self._revision is not None:
            n, total = self._revision
            self._note["design"] = f"revision {n} of {total}"

    def _finished(self, step: str, phase: str, payload: Any, meta: dict[str, Any]) -> None:
        if step in ("merge", "literature_round", "build_judge_context", "judge"):
            self._enter(phase)  # a finish without a start event still means the phase ran
        if step == "merge" and isinstance(payload, dict):
            self._papers = _count(payload.get("papers"), 0, 10_000_000)
        elif step == "literature_round":
            self._rounds += 1
            top = _count(meta.get("max_rounds"), 1)
            if top is not None:
                self._max_rounds = top
            if not (isinstance(payload, dict) and payload.get("another_round")):
                self._status["search"] = "done"
                self._note["search"] = self._summary_note()
        elif step == "writer" and self._status["report"] == "running":
            self._status["report"] = "done"

    def _round_note(self) -> str:
        note = f"round {self._rounds + 1}"
        if self._max_rounds is not None:
            note += f" of {self._max_rounds}"
        return note

    def _summary_note(self) -> str:
        note = _plural(self._rounds, "round")
        if self._papers is not None:
            note += f", {_plural(self._papers, 'paper')}"
        return note

    # -- state changes

    def _enter(self, phase: str) -> None:
        """``phase`` runs: earlier phases that were running or waiting are done; later ones are
        reset (a new attempt after a revision). Pending earlier phases stay pending."""
        index = _ORDER.index(phase)
        for key in _ORDER[:index]:
            if self._status[key] in ("running", "waiting"):
                self._status[key] = "done"
        for key in _ORDER[index + 1 :]:
            if self._status[key] in ("running", "waiting"):
                self._status[key] = "pending"
        if self._status[phase] != "stopped":
            self._status[phase] = "running"

    def _new_plan(self, pivot: int) -> None:
        self._rounds, self._max_rounds, self._papers, self._revision = (
            0, self._seed_rounds, None, None,
        )  # fmt: skip
        for key in _ORDER:
            self._status[key] = "pending"
            self._note[key] = None
        self._status["plan"] = "running"
        if pivot > 0:
            self._note["plan"] = f"refinement {pivot} of {MAX_PIVOTS}"

    def _waiting_phase(self, phase: str, earlier_done: bool = True) -> None:
        if earlier_done:
            for key in _ORDER[: _ORDER.index(phase)]:
                if self._status[key] in ("running", "waiting"):
                    self._status[key] = "done"
        self._status[phase] = "waiting"

    # -- gate and run signals (event loop)

    def gate1_open(self, has_verdict: bool) -> bool:
        """Gate 1 asks: without a verdict the plan waits, after a verdict the verdict waits."""
        with self._lock:
            before = self._items()
            if has_verdict:
                # the verdict phase is complete up to the decision; search is done
                for key in ("plan", "search"):
                    self._status[key] = "done"
                self._waiting_phase("verdict")
            else:
                self._waiting_phase("plan")
            return self._items() != before

    def gate1_decided(self, action: str) -> bool:
        """``continue``, ``refine`` or ``stop`` (the Gate1Action values)."""
        with self._lock:
            before = self._items()
            waiting = next((k for k in _ORDER if self._status[k] == "waiting"), None)
            if action == "continue" and waiting is not None:
                self._status[waiting] = "done"
            elif action == "refine":
                self._new_plan(0)  # the planner start event adds the refinement note
            elif action == "stop":
                self._stop()
            return self._items() != before

    def gate2_open(self) -> bool:
        with self._lock:
            before = self._items()
            for key in ("plan", "search", "verdict", "design"):
                if self._status[key] in ("running", "waiting"):
                    self._status[key] = "done"
            self._status["review"] = "waiting"
            self._status["report"] = "pending"
            return self._items() != before

    def gate2_decided(self, action: str, revision: int = 0, total: int = 0) -> bool:
        """``approve``, ``revise`` (``revision``: the number of the revision about to run,
        ``total``: how many there are at most) or ``stop``."""
        with self._lock:
            before = self._items()
            if action == "approve":
                self._status["review"] = "done"
            elif action == "revise":
                self._status["review"] = "pending"
                self._status["report"] = "pending"
                self._status["design"] = "running"
                n, top = _count(revision, 1, 9), _count(total, 1, 9)
                if n is not None and top is not None:
                    self._revision = (n, top)
                    self._note["design"] = f"revision {n} of {top}"
            elif action == "stop":
                self._stop()
            return self._items() != before

    def stop(self) -> bool:
        """The run ended without a report (stop, timeout, failure, budget, replay miss)."""
        with self._lock:
            before = self._items()
            self._stop()
            return self._items() != before

    def complete(self) -> bool:
        """The run finished with a report: every phase is done."""
        with self._lock:
            before = self._items()
            for key in _ORDER:
                self._status[key] = "done"
            return self._items() != before

    def _stop(self) -> None:
        """The first phase after the last finished one is the one that stopped; nothing else
        keeps running (a writer that ran for a stopped run is not a report)."""
        current: str | None = None
        if not any(s == "stopped" for s in self._status.values()):
            done = [i for i, k in enumerate(_ORDER) if self._status[k] == "done"]
            index = (max(done) + 1) if done else 0
            current = _ORDER[index] if index < len(_ORDER) else None
        for key in _ORDER:
            if self._status[key] in ("running", "waiting"):
                self._status[key] = "pending"
        if current is not None:
            self._status[current] = "stopped"
