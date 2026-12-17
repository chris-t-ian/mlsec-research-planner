"""CardController with a fake layer and a fake clock: order, coalescing, failures, honest ends."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from progress_card import CardView, EndKind, GateKind
from progress_cards import CardController
from progress_render import DONE_STATE, RUNNING_STATE, STOPPED_STATE, WAITING_STATE


class FakeCard:
    count = 0

    def __init__(self, log: list[tuple[str, CardView]], fail: bool = False) -> None:
        FakeCard.count += 1
        self.id = f"card{FakeCard.count}"
        self.log = log
        self.fail = fail

    @property
    def card_id(self) -> str | None:
        return self.id

    async def drop_action(self) -> None:
        self.log.append((self.id, CardView("dropped", "", False)))

    async def show(self, view: CardView) -> None:
        if self.fail:
            raise RuntimeError("update failed")
        self.log.append((self.id, view))


class Clock:
    def __init__(self) -> None:
        self.now = 100.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def controller(log: list[tuple[str, CardView]], clock: Clock | None = None, **kw: Any):
    clock = clock or Clock()
    return CardController(
        lambda: FakeCard(log), min_gap_s=1.0, clock=clock, sleep=clock.sleep, **kw
    )


async def test_card_opens_live_and_closes_at_the_gate_with_the_summary() -> None:
    log: list[tuple[str, CardView]] = []
    cards = controller(log)
    await cards.show("Planning the research", RUNNING_STATE, False)
    cards.set_gate(GateKind.PLAN)
    await cards.show("Waiting for your decision.", WAITING_STATE, True)
    assert [(v.title, v.running) for _, v in log] == [
        ("Planning the research", True),
        ("Plan ready", False),
    ]
    assert log[0][0] == log[1][0]  # the same card is renamed, not a second one
    assert log[1][1].body == "- done: Planning the research"


async def test_next_stretch_is_a_new_card_starting_with_the_decision_line() -> None:
    log: list[tuple[str, CardView]] = []
    clock = Clock()
    cards = controller(log, clock)
    await cards.show("Planning the research", RUNNING_STATE, False)
    await cards.show("w", WAITING_STATE, True)
    await cards.notify("Plan approved. Searching the literature.")
    clock.now += 2  # past the gap: this update is sent at once
    await cards.show("Searching literature: round 1", RUNNING_STATE, False)
    ids = [i for i, _ in log]
    assert ids[0] != ids[-1] and len(set(ids)) == 2
    assert log[-1][1].body.splitlines() == [
        "- done: Plan approved. Searching the literature.",
        "- now: Searching literature: round 1",
    ]


async def test_parent_id_is_the_open_card_and_opens_one_when_needed() -> None:
    log: list[tuple[str, CardView]] = []
    cards = controller(log)
    first = await cards.parent_id()
    assert first == log[0][0] and await cards.parent_id() == first
    await cards.show("w", WAITING_STATE, True)
    assert await cards.parent_id() != first  # a new stretch, a new card


async def test_running_updates_are_coalesced_to_one_per_gap_and_carry_the_newest() -> None:
    log: list[tuple[str, CardView]] = []
    clock = Clock()
    cards = controller(log, clock)
    await cards.show("Planning the research", RUNNING_STATE, False)  # sent at once
    for n in range(1, 6):  # a burst inside the gap
        await cards.show(f"Searching literature: round {n}", RUNNING_STATE, False)
    assert len(log) == 1
    await asyncio.sleep(0)  # let the one delayed send run
    await asyncio.sleep(0)
    assert len(log) == 2 and clock.slept == [pytest.approx(1.0)]
    assert log[1][1].body.endswith("- now: Searching literature: round 5")


async def test_closing_cancels_a_pending_update_and_nothing_is_shown_after() -> None:
    log: list[tuple[str, CardView]] = []
    cards = controller(log)
    await cards.show("Planning the research", RUNNING_STATE, False)
    await cards.show("Merging the literature results", RUNNING_STATE, False)  # pending
    await cards.show("w", WAITING_STATE, True)
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert [v.running for _, v in log] == [True, False]  # no running update after the close


async def test_a_failing_layer_never_breaks_the_run(caplog: pytest.LogCaptureFixture) -> None:
    log: list[tuple[str, CardView]] = []
    cards = CardController(lambda: FakeCard(log, fail=True), min_gap_s=0.0)
    await cards.show("Planning the research", RUNNING_STATE, False)
    await cards.notify("Plan approved.")
    await cards.show("w", WAITING_STATE, True)
    await cards.show("Finished.", DONE_STATE, True)
    assert log == []  # nothing was shown, nothing was raised


@pytest.mark.parametrize(
    ("state", "end", "title"),
    [
        (DONE_STATE, EndKind.STOPPED, "Report ready"),  # the state decides: done means completed
        (STOPPED_STATE, EndKind.STOPPED, "Stopped"),
        (STOPPED_STATE, EndKind.TIMEOUT, "Timed out"),
        (STOPPED_STATE, EndKind.ERROR, "Something went wrong"),
    ],
)
async def test_run_end_titles(state: str, end: EndKind, title: str) -> None:
    log: list[tuple[str, CardView]] = []
    cards = controller(log)
    await cards.show("Writing the report", RUNNING_STATE, False)
    cards.set_end(end)
    await cards.show("x", state, True)
    assert log[-1][1].title == title and not log[-1][1].running
    if state == STOPPED_STATE:
        assert "done" not in log[-1][1].title.lower() and "ready" not in log[-1][1].title.lower()
        assert "- done: Writing the report" not in log[-1][1].body


async def test_stopped_run_without_an_open_card_adds_no_card() -> None:
    log: list[tuple[str, CardView]] = []
    cards = controller(log)
    cards.set_end(EndKind.STOPPED)
    await cards.show("Stopped before it finished.", STOPPED_STATE, True)
    assert log == []


async def test_milestone_after_the_run_ended_goes_to_the_fallback_message() -> None:
    log: list[tuple[str, CardView]] = []
    said: list[str] = []

    async def fallback(text: str) -> None:
        said.append(text)

    cards = controller(log, fallback=fallback)
    await cards.show("Writing the report", RUNNING_STATE, False)
    await cards.show("Finished.", DONE_STATE, True)
    await cards.notify("Verdict: Partially done.")
    assert said == ["Verdict: Partially done."] and len(log) == 2  # no new card


async def test_counts_from_worker_threads_reach_the_gate_title() -> None:
    log: list[tuple[str, CardView]] = []
    cards = controller(log)
    await cards.show("Searching literature: round 1", RUNNING_STATE, False)
    await asyncio.to_thread(cards.track, "literature_round", {}, {})
    await asyncio.to_thread(cards.track, "merge", {"papers": 7}, {})
    cards.set_gate(GateKind.VERDICT)
    await cards.show("w", WAITING_STATE, True)
    assert log[-1][1].title == "Literature search - 1 round - 7 papers"


async def test_a_failed_first_send_leaves_no_unsent_card_to_update() -> None:
    log: list[tuple[str, CardView]] = []
    layers: list[FakeCard] = []

    def factory() -> FakeCard:
        layer = FakeCard(log, fail=not layers)  # only the first one fails
        layers.append(layer)
        return layer

    cards = CardController(factory, min_gap_s=0.0)
    await cards.show("Planning the research", RUNNING_STATE, False)  # the send fails
    await cards.show("Merging the literature results", RUNNING_STATE, False)
    assert (
        len(layers) == 2 and log[-1][0] == layers[1].id
    )  # a fresh card, not update() of the first
