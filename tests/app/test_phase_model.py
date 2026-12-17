"""PhaseTracker: the phase table of spec section 6 for the run sequences of section 12 and AC15
(pure model, no Chainlit)."""

from __future__ import annotations

import json
from typing import Any

from phase_model import PHASES, PhaseTracker, initial_phases


def show(t: PhaseTracker) -> str:
    """Compact stepper: ``plan:done search:running(round 1 of 3) ...``."""
    return " ".join(f"{p.key}:{p.status}" + (f"({p.note})" if p.note else "") for p in t.snapshot())


def start(t: PhaseTracker, step: str, payload: Any = None) -> None:
    t.feed("started", step, payload, None)


def finish(t: PhaseTracker, step: str, payload: Any = None, meta: Any = None) -> None:
    t.feed("finished", step, payload, meta)


def search(t: PhaseTracker, rounds: int = 3, papers: int = 27) -> None:
    for r in range(1, rounds + 1):
        start(t, "literature_worker:q1")
        finish(t, "literature_worker:q1")
        if r == rounds:
            finish(t, "merge", {"papers": papers})
        finish(t, "literature_round", {"another_round": r < rounds}, {"max_rounds": rounds})


def judge(t: PhaseTracker) -> None:
    finish(t, "build_judge_context")
    start(t, "judge")
    finish(t, "judge", "Partially done")


def test_the_table_is_the_fixed_one() -> None:
    assert [k for k, _ in PHASES] == ["plan", "search", "verdict", "design", "review", "report"]
    assert [lb for _, lb in PHASES] == [
        "Plan", "Literature search", "Verdict", "Experiment design", "Your review", "Report",
    ]  # fmt: skip
    assert all(p.status == "pending" and p.note is None for p in initial_phases())


def test_normal_run() -> None:
    t = PhaseTracker()
    start(t, "planner", {"pivot": 0, "idea": "x"})
    assert show(t).startswith("plan:running search:pending")
    finish(t, "planner")
    assert t.gate1_open(False)
    assert show(t).startswith("plan:waiting search:pending")
    assert t.gate1_decided("continue")
    assert show(t).startswith("plan:done search:pending")
    start(t, "literature_worker:q1")
    assert show(t).startswith("plan:done search:running(round 1)")
    finish(t, "literature_worker:q1")
    finish(t, "literature_round", {"another_round": True}, {"max_rounds": 3})
    start(t, "literature_worker:q1")
    assert "search:running(round 2 of 3)" in show(t)
    finish(t, "literature_round", {"another_round": True}, {"max_rounds": 3})
    start(t, "literature_worker:q1")
    finish(t, "merge", {"papers": 27})
    finish(t, "literature_round", {"another_round": False}, {"max_rounds": 3})
    assert "search:done(3 rounds, 27 papers)" in show(t)
    judge(t)
    assert "search:done(3 rounds, 27 papers) verdict:running" in show(t)
    assert t.gate1_open(True)
    assert "verdict:waiting design:pending" in show(t)
    t.gate1_decided("continue")
    assert "verdict:done design:pending" in show(t)
    start(t, "designer", {"template": "t"})
    start(t, "critic")
    assert "verdict:done design:running review:pending" in show(t)
    t.gate2_open()
    assert "design:done review:waiting report:pending" in show(t)
    t.gate2_decided("approve", 1, 2)
    assert "review:done report:pending" in show(t)
    start(t, "writer")
    assert "review:done report:running" in show(t)
    finish(t, "writer", {}, {"status": "completed"})
    t.complete()
    assert show(t) == (
        "plan:done search:done(3 rounds, 27 papers) verdict:done design:done review:done "
        "report:done"
    )


def test_budget_guard_and_unknown_steps_change_no_phase() -> None:
    t = PhaseTracker()
    start(t, "planner", {"pivot": 0})
    assert not t.feed("started", "budget_guard:planner", {"phase": "x"}, None)
    assert not t.feed("finished", "budget_guard:planner", {"fits": True}, {})
    assert not t.feed("started", "gate1", {}, None)
    assert not t.feed("started", "something_new", {}, None)
    assert not t.feed("bogus", "planner", None, None)


def test_already_done_then_design_anyway() -> None:
    t = PhaseTracker()
    start(t, "planner", {"pivot": 0})
    t.gate1_open(False)
    t.gate1_decided("continue")
    search(t, 1, 5)
    judge(t)
    t.gate1_open(True)
    assert "verdict:waiting" in show(t)
    t.gate1_decided("continue")  # design anyway
    start(t, "designer", {"template": "t"})
    assert show(t) == (
        "plan:done search:done(1 round, 5 papers) verdict:done design:running review:pending "
        "report:pending"
    )


def test_refine_after_a_verdict_starts_a_new_plan_with_a_typed_note() -> None:
    t = PhaseTracker()
    start(t, "planner", {"pivot": 0})
    t.gate1_open(False)
    t.gate1_decided("continue")
    search(t)
    judge(t)
    t.gate1_open(True)
    assert t.gate1_decided("refine")
    assert show(t) == (
        "plan:running search:pending verdict:pending design:pending review:pending report:pending"
    )
    start(t, "planner", {"pivot": 1, "idea": "x"})
    assert show(t).startswith("plan:running(refinement 1 of 2) search:pending")
    t.gate1_open(False)
    assert show(t).startswith("plan:waiting(refinement 1 of 2)")
    t.gate1_decided("continue")
    search(t, 2, 9)
    assert "search:done(2 rounds, 9 papers)" in show(t)  # counters restarted for the new plan


def test_gate2_revision() -> None:
    t = PhaseTracker()
    start(t, "designer", {"template": "t"})
    t.gate2_open()
    assert t.gate2_decided("revise", 1, 2)
    assert show(t).endswith("design:running(revision 1 of 2) review:pending report:pending")
    start(t, "designer", {"template": "t"})
    start(t, "critic")
    assert "design:running(revision 1 of 2)" in show(t)
    t.gate2_open()
    assert "design:done(revision 1 of 2) review:waiting" in show(t)
    t.gate2_decided("revise", 2, 2)
    assert "design:running(revision 2 of 2)" in show(t)


def test_stop_at_gate_1_gate_2_and_at_the_end() -> None:
    t = PhaseTracker()
    start(t, "planner", {"pivot": 0})
    t.gate1_open(False)
    t.gate1_decided("stop")
    assert show(t).startswith("plan:stopped search:pending")
    start(t, "writer")  # the writer of a stopped run is not a report
    t.stop()
    assert show(t) == (
        "plan:stopped search:pending verdict:pending design:pending review:pending report:pending"
    )

    t = PhaseTracker()
    start(t, "designer", {"template": "t"})
    t.gate2_open()
    t.gate2_decided("stop")
    start(t, "writer")
    t.stop()
    assert "design:done review:stopped report:pending" in show(t)

    t = PhaseTracker()  # timeout or cancel while searching: the running phase stops
    start(t, "planner", {"pivot": 0})
    t.gate1_open(False)
    t.gate1_decided("continue")
    start(t, "literature_worker:q1")
    t.stop()
    assert "plan:done search:stopped" in show(t)
    assert not t.stop()  # idempotent


def test_replay_miss_stops_the_running_phase() -> None:
    t = PhaseTracker()
    start(t, "planner", {"pivot": 0})
    t.gate1_open(False)
    t.gate1_decided("continue")
    search(t, 1, 3)
    start(t, "judge")
    finish(t, "judge", None, {"failure": "replay_miss", "status": "failed"})
    t.stop()
    assert "search:done(1 round, 3 papers) verdict:stopped design:pending" in show(t)


def test_budget_exhausted_before_the_designer_stops_design_not_report() -> None:
    t = PhaseTracker()
    start(t, "planner", {"pivot": 0})
    t.gate1_open(False)
    t.gate1_decided("continue")
    search(t, 1, 3)
    judge(t)
    t.gate1_open(True)
    t.gate1_decided("continue")
    start(t, "budget_guard:designer", {"phase": "designer"})
    finish(t, "budget_guard:designer", {"fits": False}, {})
    start(t, "writer")  # the writer runs for a run that ended early
    assert "verdict:done design:pending review:pending report:running" in show(t)
    t.stop()
    assert "verdict:done design:stopped review:pending report:pending" in show(t)


def test_garbage_event_fields_never_raise_and_never_become_notes() -> None:
    t = PhaseTracker()
    t.feed("started", "planner", {"pivot": "9; <script>"}, None)
    assert "refinement" not in show(t)
    t.feed("finished", "literature_round", "junk", {"max_rounds": "3<b>"})
    t.feed("finished", "merge", {"papers": True}, None)
    t.feed("finished", "literature_round", None, {"max_rounds": 10**9})
    for p in t.snapshot():
        assert p.note is None or p.note.replace(",", "").replace(" ", "").isalnum()
    t.gate2_decided("revise", 10**6, -1)
    assert "revision" not in show(t)


def test_two_gate1_passes_one_gate2_revision_and_a_stop_ac15() -> None:
    """AC15: the stepper matches the phase table for the whole run."""
    t = PhaseTracker()
    log: list[str] = []
    start(t, "planner", {"pivot": 0})
    t.gate1_open(False)  # Gate 1, pass 1 (plan)
    log.append(show(t))
    t.gate1_decided("continue")
    search(t, 3, 27)
    judge(t)
    t.gate1_open(True)  # Gate 1, pass 2 (verdict)
    log.append(show(t))
    t.gate1_decided("continue")
    start(t, "designer", {"template": "t"})
    start(t, "critic")
    t.gate2_open()
    log.append(show(t))
    t.gate2_decided("revise", 1, 2)  # Gate 2 revision
    log.append(show(t))
    start(t, "designer", {"template": "t"})
    start(t, "critic")
    t.gate2_open()
    t.gate2_decided("stop")  # the stop
    t.stop()
    log.append(show(t))
    assert log == [
        "plan:waiting search:pending verdict:pending design:pending review:pending report:pending",
        "plan:done search:done(3 rounds, 27 papers) verdict:waiting design:pending "
        "review:pending report:pending",
        "plan:done search:done(3 rounds, 27 papers) verdict:done design:done review:waiting "
        "report:pending",
        "plan:done search:done(3 rounds, 27 papers) verdict:done design:running(revision 1 of 2) "
        "review:pending report:pending",
        "plan:done search:done(3 rounds, 27 papers) verdict:done design:done(revision 1 of 2) "
        "review:stopped report:pending",
    ]


def test_snapshots_are_json_safe_and_labels_are_the_fixed_ones() -> None:
    t = PhaseTracker()
    start(t, "planner", {"pivot": 1})
    data = [p.model_dump(mode="json") for p in t.snapshot()]
    assert json.loads(json.dumps(data)) == data
    assert [d["label"] for d in data] == [lb for _, lb in PHASES]


def test_a_seeded_max_rounds_gives_round_r_of_m_from_round_one() -> None:
    t = PhaseTracker()
    t.seed_max_rounds(3)  # the typed setting, known before any round ends
    start(t, "planner", {"pivot": 0})
    t.gate1_open(False)
    t.gate1_decided("continue")
    start(t, "literature_worker:q1")
    assert "search:running(round 1 of 3)" in show(t)
    t.gate1_decided("refine")  # a new plan keeps the seed
    start(t, "planner", {"pivot": 1})
    start(t, "literature_worker:q1")
    assert "search:running(round 1 of 3)" in show(t)
    t.seed_max_rounds("junk")  # not a typed int: no note value from it
    start(t, "literature_worker:q2")
    assert "of" not in (t.snapshot()[1].note or "")


def test_handle_idea_seeds_the_rounds_from_the_typed_setting() -> None:
    from pathlib import Path

    source = (Path(__file__).resolve().parents[2] / "app" / "planner_chat.py").read_text()
    assert "tracker.seed_max_rounds(" in source and "max_lit_rounds" in source
