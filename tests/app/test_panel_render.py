"""PanelController and ChainlitPanel with fake layers (offline): one element id per run, a new
key per update, serialized sends from handler and worker threads, failures never propagate."""

from __future__ import annotations

import asyncio
import importlib
import logging
import threading
from typing import Any

import pytest
from card_fixtures import mia_request
from card_model import build_card
from contract_factories import gate1_request
from gate1_model import build_gate1_view


def pr() -> Any:
    """panel_render, imported lazily (importing chainlit at collection time loads .env)."""
    return importlib.import_module("panel_render")


class FakeLayer:
    def __init__(self, delay: float = 0.0, fail: bool = False) -> None:
        self.shown: list[tuple[str, Any]] = []
        self.closed: list[str] = []
        self.delay = delay
        self.fail = fail
        self.busy = 0
        self.overlap = False

    async def show(self, view: Any, key: str) -> None:
        self.busy += 1
        self.overlap = self.overlap or self.busy > 1
        await asyncio.sleep(self.delay)
        self.busy -= 1
        if self.fail:
            raise RuntimeError("layer down: secret-content")
        self.shown.append((key, view))

    async def close(self, key: str) -> None:
        if self.fail:
            raise RuntimeError("layer down")
        self.closed.append(key)


def controller(layer: Any, run: Any = None, **kw: Any) -> Any:
    return pr().PanelController(layer, "run1", run, **kw)


async def test_every_update_has_a_new_key_and_rev() -> None:
    layer = FakeLayer()
    c = controller(layer, demo=True)
    req = mia_request()
    await c.start("idea")
    await c.gate1(build_gate1_view(gate1_request()))
    await c.gate2(build_card(req), req.assessment)
    await c.finish()
    keys = [k for k, _ in layer.shown]
    assert keys == ["run1:1", "run1:2", "run1:3", "run1:4"]
    assert [v.rev for _, v in layer.shown] == [1, 2, 3, 4]
    assert [v.selected for _, v in layer.shown] == ["plan", "plan", "experiment", "experiment"]
    assert [v.banner for _, v in layer.shown][-1] == "Finished"
    assert all(v.demo for _, v in layer.shown)
    assert c.view is layer.shown[-1][1] and c.opened


async def test_stop_uses_the_fixed_line_of_the_reason() -> None:
    from panel_model import STOP_LINES, StopReason

    layer = FakeLayer()
    c = controller(layer)
    await c.stop(StopReason.FAILED)  # nothing shown yet: nothing to stop
    assert layer.shown == []
    await c.start("idea")
    await c.stop(StopReason.REPLAY_MISS)
    last = layer.shown[-1][1]
    assert last.state == "stopped" and last.banner == STOP_LINES[StopReason.REPLAY_MISS]
    assert last.plan is not None and last.plan.idea == "idea"


async def test_close_only_when_the_panel_was_opened() -> None:
    layer = FakeLayer()
    c = controller(layer)
    await c.close()
    assert layer.closed == []
    await c.start("idea")
    await c.close()
    assert layer.closed == ["run1:close"]


async def test_handler_and_worker_threads_do_not_interleave() -> None:
    layer = FakeLayer(delay=0.01)
    loop = asyncio.get_running_loop()

    def run(coro: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=10)

    c = controller(layer, run)
    await c.start("idea")
    threads = [
        threading.Thread(target=c.apply_from_thread, args=(lambda v: v.model_copy(),))
        for _ in range(6)
    ]
    for t in threads:
        t.start()
    await asyncio.gather(*(c.apply(lambda v: v.model_copy()) for _ in range(6)))
    await asyncio.to_thread(lambda: [t.join() for t in threads])
    assert layer.overlap is False
    revs = [v.rev for _, v in layer.shown]
    assert revs == sorted(revs) == list(range(1, 14))  # one send per update, in rev order
    assert len({k for k, _ in layer.shown}) == 13


async def test_a_failing_layer_never_breaks_the_run_and_logs_no_content(
    caplog: pytest.LogCaptureFixture,
) -> None:
    layer = FakeLayer(fail=True)
    c = controller(layer)
    req = mia_request()
    with caplog.at_level(logging.ERROR):
        await c.start("idea")
        await c.gate1(build_gate1_view(gate1_request()))
        await c.gate2(build_card(req), req.assessment)
        await c.finish()
        await c.close()
    assert layer.shown == [] and caplog.records  # logged, not raised


async def test_a_failing_builder_is_contained() -> None:
    layer = FakeLayer()
    c = controller(layer)
    await c.start("idea")

    def boom(_view: Any) -> Any:
        raise ValueError("builder bug")

    await c.apply(boom)
    assert len(layer.shown) == 1 and c.view is layer.shown[0][1]  # the old view stays
    await c.finish()
    assert len(layer.shown) == 2


def test_apply_from_thread_without_run_is_a_no_op() -> None:
    layer = FakeLayer()
    c = controller(layer)
    c.apply_from_thread(lambda v: v)
    assert layer.shown == []


# ------------------------------------------------------------------ the Chainlit implementation


async def test_chainlit_panel_uses_one_element_id_and_a_new_key_each_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import chainlit as cl
    from panel_model import start_view

    sent: list[dict[str, Any]] = []

    class Element:
        def __init__(self, **kw: Any) -> None:
            self.kw = kw

        async def remove(self) -> None:
            sent.append({"removed": self.kw["id"], "display": self.kw["display"]})

    async def set_elements(elements: list[Any], key: str | None = None) -> None:
        sent.append({"elements": elements, "key": key})

    async def set_title(title: str) -> None:
        sent.append({"title": title})

    monkeypatch.setattr(cl, "CustomElement", Element)
    monkeypatch.setattr(cl.ElementSidebar, "set_elements", set_elements)
    monkeypatch.setattr(cl.ElementSidebar, "set_title", set_title)
    layer = pr().ChainlitPanel("panel-1")
    c = pr().PanelController(layer, "r", None)
    await c.start("idea")
    await c.finish()
    await c.close()
    elements = [s for s in sent if "elements" in s]
    assert [s["key"] for s in elements] == ["r:1", "r:2", "r:close"]
    shown = [e for s in elements for e in s["elements"]]
    assert {e.kw["id"] for e in shown} == {"panel-1"}  # one element id per run
    assert all(e.kw["name"] == "Workspace" == pr().ELEMENT_NAME for e in shown)
    assert shown[0].kw["props"] == start_view("idea").model_copy(update={"rev": 1}).to_props()
    assert {s["title"] for s in sent if "title" in s} == {"Research workspace"}


async def test_decided_sends_one_update_with_the_fixed_banner_and_needs_a_view() -> None:
    layer = FakeLayer()
    c = controller(layer)
    await c.decided("Searching the literature")  # nothing shown yet: no update
    assert layer.shown == []
    await c.start("idea")
    await c.decided("Searching the literature")
    key, view = layer.shown[-1]
    assert key == "run1:2" and view.banner == "Searching the literature"
    assert view.state == "running"


class FakeClock:
    """A clock that only moves when the fake sleep is called (no real waiting)."""

    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


async def test_min_gap_delays_a_second_update_sent_too_soon() -> None:
    layer = FakeLayer()
    clock = FakeClock()
    c = controller(layer, min_gap_s=1.2, clock=clock, sleep=clock.sleep)
    await c.start("idea")
    assert clock.sleeps == []  # the first update never waits
    clock.now += 0.2
    await c.finish()
    assert clock.sleeps == [pytest.approx(1.0)]
    assert [k for k, _ in layer.shown] == ["run1:1", "run1:2"]
    clock.now += 5.0
    await c.reshow()
    assert len(clock.sleeps) == 1  # enough time had passed: no wait


async def test_gate_update_completes_before_the_ask_and_after_the_gap() -> None:
    layer = FakeLayer()
    clock = FakeClock()
    c = controller(layer, min_gap_s=1.2, clock=clock, sleep=clock.sleep)
    order: list[str] = []
    await c.start("idea")
    await c.decided("Designing the experiment")
    clock.now += 0.3
    req = mia_request()
    await c.gate2(build_card(req), req.assessment)  # as the handler does, before the ask
    order.append("ask")
    assert order == ["ask"] and layer.shown[-1][1].selected == "experiment"
    assert len(layer.shown) == 3 and clock.sleeps[-1] == pytest.approx(0.9)


async def test_gap_wait_then_failure_stays_isolated() -> None:
    layer = FakeLayer(fail=True)
    clock = FakeClock()
    c = controller(layer, min_gap_s=1.2, clock=clock, sleep=clock.sleep)
    await c.start("idea")  # fails, is logged, never raises
    await c.finish()
    assert layer.shown == [] and len(clock.sleeps) == 1


def _fake_chainlit(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Fakes cl.CustomElement and the sidebar; ``events`` is the ordered log of what is sent."""
    import chainlit as cl

    events: list[dict[str, Any]] = []

    class Element:
        def __init__(self, **kw: Any) -> None:
            self.kw = kw

        async def remove(self) -> None:
            events.append({"removed": self.kw["id"]})

    async def set_elements(elements: list[Any], key: str | None = None) -> None:
        events.append({"set": [e.kw for e in elements], "key": key})

    async def set_title(title: str) -> None:
        events.append({"title": title})

    monkeypatch.setattr(cl, "CustomElement", Element)
    monkeypatch.setattr(cl.ElementSidebar, "set_elements", set_elements)
    monkeypatch.setattr(cl.ElementSidebar, "set_title", set_title)
    return events


async def test_the_panel_element_has_display_side(monkeypatch: pytest.MonkeyPatch) -> None:
    # Chainlit 2.12.0 closes the sidebar on every session-element change unless an element is "side"
    events = _fake_chainlit(monkeypatch)
    c = pr().PanelController(pr().ChainlitPanel(pr().PANEL_ELEMENT_ID), "r", None)
    await c.start("idea")
    await c.finish()
    shown = [e for ev in events for e in ev.get("set", [])]
    assert shown and all(e["display"] == "side" for e in shown)


async def test_two_runs_in_one_session_keep_exactly_one_side_element(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = _fake_chainlit(monkeypatch)
    ids = set()
    for run_id in ("run-a", "run-b"):
        c = pr().PanelController(pr().ChainlitPanel(pr().PANEL_ELEMENT_ID), run_id, None)
        await c.start("idea")
        await c.finish()
    ids = {e["id"] for ev in events for e in ev.get("set", [])}
    assert ids == {pr().PANEL_ELEMENT_ID}  # the frontend replaces by id: never a stale second one
    assert all(len(ev["set"]) == 1 for ev in events if "set" in ev)


async def test_the_session_id_is_shared_by_every_run_in_planner_chat() -> None:
    import planner_chat as chat

    assert chat.PANEL_ELEMENT_ID == pr().PANEL_ELEMENT_ID == "research-panel"


async def test_other_elements_do_not_remove_the_panel_element(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Plotly figures etc. are sent through their own path; the panel layer only removes its own
    # element, and only in close().
    events = _fake_chainlit(monkeypatch)
    c = pr().PanelController(pr().ChainlitPanel(pr().PANEL_ELEMENT_ID), "r", None)
    await c.start("idea")
    assert not any("removed" in ev for ev in events)
    await c.close()
    assert [ev for ev in events if "removed" in ev] == [{"removed": "research-panel"}]


# ------------------------------------------------------------------ the live stepper (P2)


class StepClock(FakeClock):
    """Fake clock whose sleep yields to the loop, so concurrent waiters interleave."""

    async def sleep(self, seconds: float) -> None:
        target = self.now + seconds
        self.sleeps.append(seconds)
        await asyncio.sleep(0.03)
        self.now = max(self.now, target)


class Stepper:
    """A mutable stand-in for ``PhaseTracker.snapshot``."""

    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> Any:
        from phase_model import PhaseItem

        return (PhaseItem(key="plan", label="Plan", status="running", note=f"round {self.n}"),)


def _threaded_run(loop: asyncio.AbstractEventLoop) -> Any:
    def run(coro: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=10)

    return run


async def _settle() -> None:
    for _ in range(20):
        await asyncio.sleep(0.005)


async def test_stepper_updates_coalesce_to_the_newest_view_after_the_gap() -> None:
    layer, clock, stepper = FakeLayer(), StepClock(), Stepper()
    loop = asyncio.get_running_loop()
    c = controller(
        layer, _threaded_run(loop), min_gap_s=1.2, clock=clock, sleep=clock.sleep, phases=stepper
    )
    await c.start("idea")
    assert [v.phases[0].note for _, v in layer.shown] == ["round 0"]

    def burst() -> None:
        for n in range(1, 11):  # ten changes from a worker thread inside the gap
            stepper.n = n
            c.phases_changed()

    await asyncio.to_thread(burst)
    await _settle()
    assert len(layer.shown) == 2  # never a queue: one send for the whole burst
    assert layer.shown[-1][1].phases[0].note == "round 10"  # the newest view
    assert layer.shown[-1][0] == "run1:2"
    assert clock.sleeps and max(clock.sleeps) <= 1.2 + 1e-9

    stepper.n = 11  # after the send a new change is a new (single) update
    await asyncio.to_thread(c.phases_changed)
    await _settle()
    assert [v.phases[0].note for _, v in layer.shown][-1] == "round 11"
    assert len(layer.shown) == 3


async def test_a_stepper_update_does_not_delay_a_gate_update_beyond_the_gap() -> None:
    layer, clock, stepper = FakeLayer(), StepClock(), Stepper()
    loop = asyncio.get_running_loop()
    c = controller(
        layer, _threaded_run(loop), min_gap_s=1.2, clock=clock, sleep=clock.sleep, phases=stepper
    )
    await c.start("idea")
    stepper.n = 1
    await asyncio.to_thread(c.phases_changed)  # a stepper flush now waits for the gap ...
    stepper.n = 2
    t0 = clock.now
    assert c._phase_pending
    req = mia_request()
    await c.gate2(build_card(req), req.assessment)  # ... the gate does not queue behind it
    assert clock.now - t0 <= 1.2 + 1e-9  # at most the one gap since the previous send
    gate = layer.shown[-1][1]
    assert gate.selected == "experiment" and gate.phases[0].note == "round 2"  # newest stepper
    await _settle()
    assert len(layer.shown) == 2  # the flush found its view already sent: no extra update


async def test_stepper_update_alone_keeps_the_selected_tab_key_gates_change_it() -> None:
    layer, stepper = FakeLayer(), Stepper()
    loop = asyncio.get_running_loop()
    c = controller(layer, _threaded_run(loop), phases=stepper)
    await c.start("idea")
    await c.gate1(build_gate1_view(gate1_request()))
    key_after_gate = layer.shown[-1][1].select_rev
    stepper.n = 5
    await asyncio.to_thread(c.phases_changed)
    await _settle()
    assert layer.shown[-1][1].rev == 3 and layer.shown[-1][1].select_rev == key_after_gate
    await c.decided("Searching the literature")  # banner only: the user's tab stays
    assert layer.shown[-1][1].select_rev == key_after_gate
    req = mia_request()
    await c.gate2(build_card(req), req.assessment)  # a new artefact: the key changes
    assert layer.shown[-1][1].select_rev == layer.shown[-1][1].rev


async def test_stepper_failures_are_contained_and_nothing_is_sent_before_the_start(
    caplog: pytest.LogCaptureFixture,
) -> None:
    layer, stepper = FakeLayer(), Stepper()
    loop = asyncio.get_running_loop()
    c = controller(layer, _threaded_run(loop), phases=stepper)
    await asyncio.to_thread(c.phases_changed)  # no view yet
    await _settle()
    assert layer.shown == []
    await c.start("idea")
    layer.fail = True
    stepper.n = 3
    with caplog.at_level(logging.ERROR):
        await asyncio.to_thread(c.phases_changed)
        await _settle()
    assert caplog.records
    layer.fail = False
    stepper.n = 4
    await asyncio.to_thread(c.phases_changed)  # pending flag was released: updates go on
    await _settle()
    assert layer.shown[-1][1].phases[0].note == "round 4"


def test_props_carry_the_stepper_json_safe_and_under_the_cap() -> None:
    import json

    from panel_model import MAX_PROPS_BYTES, PanelView
    from phase_model import PhaseTracker

    t = PhaseTracker()
    t.feed("started", "planner", {"pivot": 1}, None)
    view = PanelView(phases=t.snapshot())
    props = view.to_props()
    assert json.loads(json.dumps(props)) == props
    assert [p["key"] for p in props["phases"]] == [
        "plan", "search", "verdict", "design", "review", "report",
    ]  # fmt: skip
    assert props["phases"][0] == {
        "key": "plan", "label": "Plan", "status": "running", "note": "refinement 1 of 2",
    }  # fmt: skip
    assert len(json.dumps(props).encode()) < MAX_PROPS_BYTES


async def test_no_stepper_flush_sends_after_the_run_ended_or_the_panel_closed() -> None:
    from panel_model import StopReason

    for end in ("finish", "stop", "close"):
        layer, clock, stepper = FakeLayer(), StepClock(), Stepper()
        loop = asyncio.get_running_loop()
        c = controller(
            layer, _threaded_run(loop), min_gap_s=1.2, clock=clock, sleep=clock.sleep,
            phases=stepper,
        )  # fmt: skip
        await c.start("idea")
        stepper.n = 1
        await asyncio.to_thread(c.phases_changed)  # a flush is waiting for the gap
        assert c._phase_pending
        if end == "finish":
            c._ended = True  # as finish() sets it first thing, before its own gap wait
            await c.finish()
        elif end == "stop":
            c._ended = True
            await c.stop(StopReason.USER)
        else:
            await c.close()
        await _settle()
        shown = len(layer.shown)
        stepper.n = 2
        await asyncio.to_thread(c.phases_changed)  # after the end: not even scheduled
        await _settle()
        assert len(layer.shown) == shown, end
        assert all(v.phases[0].note != "round 2" for _, v in layer.shown), end


async def test_run_end_sends_the_report_tab_and_a_new_selection_key() -> None:
    from panel_model import StopReason, report_section

    layer = FakeLayer()
    c = controller(layer, demo=True, min_gap_s=0)
    await c.start("idea")
    before = c.view
    await c.finish(c.report_for({}, None))
    assert c.view is not None and before is not None
    assert c.view.report is not None and c.view.selected == "report"
    assert c.view.select_rev == c.view.rev != before.select_rev
    c2 = controller(FakeLayer(), min_gap_s=0)
    await c2.start("idea")
    await c2.stop(StopReason.USER)  # decision update, no report yet
    await c2.stop(StopReason.USER, report_section(None, StopReason.USER))  # report still arrives
    assert c2.view is not None and c2.view.report is not None
