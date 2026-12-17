"""Pure card-state model: titles, lines, transitions (gates, stop, timeout, error)."""

from __future__ import annotations

import re

import pytest
from panel_model import StopReason
from progress_card import (
    CardModel,
    EndKind,
    GateKind,
    end_kind_for,
)

AVATAR = re.compile(r"^[a-zA-Z0-9_ .-]+$")  # chainlit server.get_avatar


def search(model: CardModel, rounds: int = 3, papers: int = 112) -> None:
    for n in range(1, rounds + 1):
        model.activity(f"Searching literature: round {n} of {rounds}, worker q1")
        model.track("literature_round", {"another_round": n < rounds}, {"rounds": n})
    model.track("merge", {"papers": papers, "passages": 3}, {})
    model.activity("Merging the literature results")


GATE_TITLES = [
    (GateKind.PLAN, {}, "Plan ready"),
    (GateKind.VERDICT, {"rounds": 3, "papers": 112}, "Literature search - 3 rounds - 112 papers"),
    (GateKind.VERDICT, {"rounds": 1, "papers": 1}, "Literature search - 1 round - 1 paper"),
    (GateKind.VERDICT, {"rounds": 2, "papers": None}, "Literature search - 2 rounds"),
    (GateKind.VERDICT, {}, "Literature search"),
    (GateKind.EXPERIMENT, {"critics": 2}, "Experiment design - critic 2 rounds"),
    (GateKind.EXPERIMENT, {"critics": 1}, "Experiment design - critic 1 round"),
    (GateKind.EXPERIMENT, {}, "Experiment plan ready"),
    (
        GateKind.EXPERIMENT,
        {"rounds": 2, "papers": 9, "critics": 1},
        "Literature search and experiment design - 2 rounds - 9 papers - critic 1 round",
    ),
]


@pytest.mark.parametrize(("gate", "counts", "title"), GATE_TITLES)
def test_gate_titles(gate: GateKind, counts: dict[str, int | None], title: str) -> None:
    model = CardModel()
    model.begin()
    for _ in range(counts.get("rounds") or 0):
        model.track("literature_round", {}, {})
    if counts.get("papers") is not None:
        model.track("merge", {"papers": counts["papers"]}, {})
    for _ in range(counts.get("critics") or 0):
        model.track("critic", {}, {})
    view = model.gate_view(gate)
    assert view.title == title
    assert not view.running and AVATAR.match(view.title)


def test_search_title_carries_no_verdict() -> None:
    model = CardModel()
    search(model)
    model.milestone("Verdict: Already done.")
    view = model.gate_view(GateKind.VERDICT)
    assert "done" not in view.title.lower() and "verdict" not in view.title.lower()
    assert "- done: Verdict: Already done." in view.body  # the line itself is inside the card


def test_running_view_shows_done_lines_and_the_current_activity() -> None:
    model = CardModel()
    model.milestone("Plan approved. Searching the literature.")
    model.activity("Searching literature: round 1, worker q1")
    model.activity("Searching literature: round 2 of 3, worker q2")  # same stage: no new line
    view = model.running_view()
    assert view.running and view.title == "Searching literature - round 2 of 3"  # no worker id
    assert view.body.splitlines() == [
        "- done: Plan approved. Searching the literature.",
        "- now: Searching literature: round 2 of 3",
    ]
    model.activity("Merging the literature results")
    assert "- done: Searching literature" in model.running_view().body.splitlines()


def test_repeated_stage_is_one_done_line_and_ephemeral_texts_are_never_done() -> None:
    model = CardModel()
    model.activity("Applying your decision")
    model.activity("Working on the run.")
    search(model, rounds=3)
    lines = model.gate_view(GateKind.VERDICT).body.splitlines()
    assert lines.count("- done: Searching literature") == 1
    assert not [line for line in lines if "Applying" in line or "Working on" in line]


def test_gate_closes_the_current_stage_as_done() -> None:
    model = CardModel()
    model.activity("Planning the research")
    view = model.gate_view(GateKind.PLAN)
    assert view.body == "- done: Planning the research" and view.title == "Plan ready"


def test_card_is_new_after_a_gate() -> None:
    model = CardModel()
    search(model)
    model.gate_view(GateKind.VERDICT)
    model.reset()
    assert not model.is_open
    model.milestone("Plan approved. Searching the literature.")
    view = model.gate_view(GateKind.EXPERIMENT)
    assert view.title == "Experiment plan ready"  # counters of the old stretch are gone
    assert view.body == "- done: Plan approved. Searching the literature."


@pytest.mark.parametrize(
    ("end", "title", "error"),
    [
        (EndKind.COMPLETED, "Report ready", False),
        (EndKind.STOPPED, "Stopped", True),  # marked like the old Status row
        (EndKind.TIMEOUT, "Timed out", True),
        (EndKind.ERROR, "Something went wrong", True),
    ],
)
def test_end_titles(end: EndKind, title: str, error: bool) -> None:
    model = CardModel()
    model.activity("Writing the report")
    view = model.end_view(end)
    assert view.title == title and view.error is error and not view.running
    assert AVATAR.match(view.title)
    if end == EndKind.COMPLETED:
        assert view.body == "- done: Writing the report"
    else:  # never "done" for work that did not finish
        assert view.body == "- not finished: Writing the report"
        assert "done" not in view.title.lower() and "ready" not in view.title.lower()


@pytest.mark.parametrize(
    ("reason", "end"),
    [
        (None, EndKind.COMPLETED),
        (StopReason.USER, EndKind.STOPPED),
        (StopReason.BUDGET, EndKind.STOPPED),
        (StopReason.REPLAY_MISS, EndKind.STOPPED),
        (StopReason.ENDED, EndKind.STOPPED),
        (StopReason.TIMEOUT, EndKind.TIMEOUT),
        (StopReason.ERROR, EndKind.ERROR),
        (StopReason.FAILED, EndKind.ERROR),
        (StopReason.SETUP, EndKind.ERROR),
    ],
)
def test_end_kind_for_every_stop_reason(reason: StopReason | None, end: EndKind) -> None:
    assert end_kind_for(reason) == end


def test_every_stop_reason_has_an_end_kind() -> None:
    assert {end_kind_for(r) for r in StopReason} <= set(EndKind) - {EndKind.COMPLETED}


def test_two_gate1_rounds_make_two_independent_cards() -> None:
    model = CardModel()
    titles = []
    for rounds in (2, 3):  # dev-01: refine after the first verdict, search again
        model.milestone("Plan approved. Searching the literature.")
        search(model, rounds=rounds, papers=10 * rounds)
        titles.append(model.gate_view(GateKind.VERDICT).title)
        model.reset()
    assert titles == [
        "Literature search - 2 rounds - 20 papers",
        "Literature search - 3 rounds - 30 papers",
    ]


def test_hostile_activity_text_cannot_break_the_title() -> None:
    model = CardModel()
    model.activity("Searching literature: <script>alert(1)</script> \\ [x](http://e)")
    assert AVATAR.match(model.running_view().title)


def test_round_total_comes_from_the_seed_or_the_core_metadata() -> None:
    model = CardModel()
    model.seed_max_rounds(3)
    model.activity("Searching literature: round 1, worker q1")
    assert model.running_view().title == "Searching literature - round 1 of 3"
    model.seed_max_rounds(True)  # not a count: ignored
    other = CardModel()
    other.activity("Searching literature: round 1, worker q1")
    assert other.running_view().title == "Searching literature - round 1"
    other.track("literature_round", {}, {"max_rounds": 4})
    other.activity("Searching literature: round 2, worker q1")
    assert other.running_view().title == "Searching literature - round 2 of 4"
