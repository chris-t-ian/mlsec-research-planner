"""PlannerState survives the SQLite checkpointer with its contract types intact.

Runs under LANGGRAPH_STRICT_MSGPACK=true (tests/conftest.py): a type missing from
contracts.CHECKPOINT_TYPES comes back as a dict instead of its class.

LangGraph's strict mode also derives an allow-list from the state schema and node input
annotations at compile time. The test worker therefore takes an unannotated payload, so the
Send(WorkerTask) round-trip is covered by CHECKPOINT_TYPES alone, as is the interrupt payload.
"""

from __future__ import annotations

import enum
import logging
import operator
import types
import typing
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any, get_args, get_origin, get_type_hints

import contract_factories as f
import pytest
from langgraph.checkpoint.serde import _msgpack
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt
from pydantic import BaseModel

from mlsec_planner.agent.planner.checkpoint import (
    make_async_checkpointer,
    make_checkpointer,
)
from mlsec_planner.contracts import (
    CHECKPOINT_TYPES,
    Gate1Decision,
    Gate1Request,
    Gate2Request,
    LiteratureFindings,
    MIAGenLRAConfig,
    PlannerState,
    ResearchPlan,
    RunStatus,
    WorkerTask,
    checkpoint_allowlist,
)

THREAD = {"configurable": {"thread_id": "run-1"}}

PLAN_0 = f.research_plan()
PLAN_1 = f.research_plan(pivot=1, idea="Does Gen-LRA work against CTGAN trained on Adult?")
CALL_A = f.llm_call(node="a")
CALL_B = f.llm_call(node="b")
TASKS = [f.worker_task(sub_question=f.sub_question(q)) for q in ("q1", "q2")]
GATE1_REQUEST = f.gate1_request()
GATE1_DECISION = Gate1Decision(action="continue", note="looks fine")
ASSESSMENT = f.assessment()
DESIGN = f.design()


# --------------------------------------------------------------------------- strict mode


def test_strict_msgpack_is_active() -> None:
    assert _msgpack.STRICT_MSGPACK_ENABLED, (
        "LANGGRAPH_STRICT_MSGPACK was not set before langgraph was imported (tests/conftest.py)"
    )


# --------------------------------------------------------------------- allow-list coverage


def _model_types(tp: Any) -> set[type]:
    """Contract classes inside an annotation: unwraps Annotated, Optional/Union and list."""
    origin = get_origin(tp)
    if origin is Annotated:
        return _model_types(get_args(tp)[0])
    if origin in (typing.Union, types.UnionType, list):
        return {t for arg in get_args(tp) for t in _model_types(arg)}
    if isinstance(tp, type) and issubclass(tp, BaseModel | enum.Enum):
        return {tp}
    return set()


def test_checkpoint_types_cover_state_and_payloads() -> None:
    hints = get_type_hints(PlannerState, include_extras=True)
    needed = {t for hint in hints.values() for t in _model_types(hint)}
    needed |= {Gate1Request, Gate2Request, WorkerTask}
    missing = {t.__name__ for t in needed} - {t.__name__ for t in CHECKPOINT_TYPES}
    assert not missing, f"add to contracts.CHECKPOINT_TYPES: {sorted(missing)}"


def test_type_walker_unwraps_annotations() -> None:
    hint = Annotated[list[ResearchPlan], operator.add]
    assert _model_types(hint) == {ResearchPlan}
    assert _model_types(Gate1Decision | None) == {Gate1Decision}
    assert _model_types(RunStatus) == {RunStatus}
    assert _model_types(int) == set()


def test_allowlist_matches_types() -> None:
    assert checkpoint_allowlist() == [(t.__module__, t.__qualname__) for t in CHECKPOINT_TYPES]


@pytest.fixture
def saver(tmp_path: Path) -> Iterator[SqliteSaver]:
    s = make_checkpointer(tmp_path / "cp.sqlite")
    yield s
    s.conn.close()


def test_serde_round_trips_every_allowed_model(saver: SqliteSaver) -> None:
    samples = f.one_of_each()
    allowed_models = [t for t in CHECKPOINT_TYPES if issubclass(t, BaseModel)]
    for t in allowed_models:
        obj = samples[t]
        back = saver.serde.loads_typed(saver.serde.dumps_typed(obj))
        assert type(back) is t
        assert back == obj
    for e in (t for t in CHECKPOINT_TYPES if issubclass(t, enum.Enum)):
        member = next(iter(e))
        back = saver.serde.loads_typed(saver.serde.dumps_typed(member))
        assert type(back) is e
        assert back is member


# ------------------------------------------------------------ v1.0.1: Gate1Request.error


@pytest.mark.parametrize(
    "request_",
    [
        f.gate1_request(),
        f.gate1_request(pivots_left=0, error="No pivots left: choose continue or stop."),
    ],
    ids=["without-error", "with-error"],
)
def test_gate1_request_error_round_trips(saver: SqliteSaver, request_: Gate1Request) -> None:
    from_json = Gate1Request.model_validate_json(request_.model_dump_json())
    assert from_json == request_
    back = saver.serde.loads_typed(saver.serde.dumps_typed(request_))
    assert type(back) is Gate1Request
    assert back == request_
    assert back.error == request_.error


# ----------------------------------------------------------------------- graph round-trip


def node_a(state: PlannerState) -> dict[str, Any]:
    return {
        "plans": [PLAN_0],
        "findings": [f.findings(sub_question_id="q0")],
        "llm_calls": [CALL_A],
        "status": RunStatus.RUNNING,
    }


def fan_out(state: PlannerState) -> list[Send]:
    return [Send("worker", t) for t in TASKS]


def worker(task: Any) -> dict[str, Any]:  # deliberately not annotated as WorkerTask
    if not isinstance(task, WorkerTask):
        raise TypeError(f"Send payload came back as {type(task).__name__}")
    return {
        "findings": [f.findings(sub_question_id=task.sub_question.id)],
        "llm_calls": [f.llm_call(node=f"worker-{task.sub_question.id}")],
    }


def node_b(state: PlannerState) -> dict[str, Any]:
    decision = interrupt(GATE1_REQUEST)
    if not isinstance(decision, Gate1Decision):
        raise TypeError(f"resume value came back as {type(decision).__name__}")
    return {
        "gate1": decision,
        "plans": [PLAN_1],
        "findings": [f.findings(pivot=1, sub_question_id="q9")],
        "llm_calls": [CALL_B],
        "assessment": ASSESSMENT,
        "design": DESIGN,
        "status": RunStatus.COMPLETED,
    }


def _graph(checkpointer: Any) -> Any:
    g = StateGraph(PlannerState)
    g.add_node("a", node_a)
    g.add_node("worker", worker)
    g.add_node("b", node_b)
    g.add_edge(START, "a")
    g.add_conditional_edges("a", fan_out, ["worker"])
    g.add_edge("worker", "b")
    g.add_edge("b", END)
    return g.compile(checkpointer=checkpointer, interrupt_before=["worker"])


def _phase(path: Path, fn: Any) -> Any:
    """Each phase uses a fresh saver, so everything it reads comes from the database file."""
    s = make_checkpointer(path)
    try:
        return fn(_graph(s))
    finally:
        s.conn.close()


def _assert_final_values(values: dict[str, Any]) -> None:
    assert values["plans"] == [PLAN_0, PLAN_1]
    assert all(type(p) is ResearchPlan for p in values["plans"])
    assert all(type(x) is LiteratureFindings for x in values["findings"])
    assert [x.sub_question_id for x in values["findings"]] == ["q0", "q1", "q2", "q9"]
    assert [c.node for c in values["llm_calls"]] == ["a", "worker-q1", "worker-q2", "b"]
    assert type(values["gate1"]) is Gate1Decision
    assert values["gate1"] == GATE1_DECISION
    assert values["assessment"] == ASSESSMENT
    assert type(values["assessment"]) is type(ASSESSMENT)
    assert values["design"] == DESIGN
    assert type(values["design"].config) is MIAGenLRAConfig
    assert type(values["status"]) is RunStatus
    assert values["status"] is RunStatus.COMPLETED


def _assert_no_serde_logs(caplog: pytest.LogCaptureFixture) -> None:
    serde_logs = [r.getMessage() for r in caplog.records if "serde" in r.name]
    assert not serde_logs, serde_logs


def test_state_round_trip(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="langgraph")
    db = tmp_path / "checkpoints" / "cp.sqlite"

    # 1. a runs, the two Send(WorkerTask) packets wait in the checkpoint.
    _phase(db, lambda app: app.invoke({"run_id": "run-1", "idea": PLAN_0.idea}, THREAD))
    pending = _phase(db, lambda app: app.get_state(THREAD))
    assert pending.next == ("worker", "worker")

    # 2. workers run from the reloaded Send payloads; b interrupts with a Gate1Request.
    out = _phase(db, lambda app: app.invoke(None, THREAD))
    assert out["__interrupt__"][0].value == GATE1_REQUEST
    waiting = _phase(db, lambda app: app.get_state(THREAD))
    payload = waiting.tasks[0].interrupts[0].value
    assert type(payload) is Gate1Request
    assert payload == GATE1_REQUEST

    # 3. resume with a Gate1Decision.
    _phase(db, lambda app: app.invoke(Command(resume=GATE1_DECISION), THREAD))

    # 4. reload the final state.
    values = _phase(db, lambda app: app.get_state(THREAD)).values

    _assert_final_values(values)
    _assert_no_serde_logs(caplog)


async def _aphase(path: Path, fn: Any) -> Any:
    s = await make_async_checkpointer(path)
    try:
        return await fn(_graph(s))
    finally:
        await s.conn.close()


async def test_async_state_round_trip(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="langgraph")
    db = tmp_path / "checkpoints" / "cp_async.sqlite"

    await _aphase(db, lambda app: app.ainvoke({"run_id": "run-1", "idea": PLAN_0.idea}, THREAD))
    pending = await _aphase(db, lambda app: app.aget_state(THREAD))
    assert pending.next == ("worker", "worker")

    out = await _aphase(db, lambda app: app.ainvoke(None, THREAD))
    assert out["__interrupt__"][0].value == GATE1_REQUEST
    waiting = await _aphase(db, lambda app: app.aget_state(THREAD))
    payload = waiting.tasks[0].interrupts[0].value
    assert type(payload) is Gate1Request
    assert payload == GATE1_REQUEST

    await _aphase(db, lambda app: app.ainvoke(Command(resume=GATE1_DECISION), THREAD))

    values = (await _aphase(db, lambda app: app.aget_state(THREAD))).values
    _assert_final_values(values)
    _assert_no_serde_logs(caplog)


def test_without_allowlist_interrupt_payload_degrades(tmp_path: Path) -> None:
    """Negative control: proves strict mode bites, so the test above is meaningful."""
    import sqlite3

    conn = sqlite3.connect(tmp_path / "plain.sqlite", check_same_thread=False)
    try:
        plain = SqliteSaver(conn, serde=JsonPlusSerializer())
        plain.setup()
        g = StateGraph(PlannerState)
        g.add_node("b", node_b)
        g.add_edge(START, "b")
        g.add_edge("b", END)
        app = g.compile(checkpointer=plain)
        app.invoke({"run_id": "run-1"}, THREAD)
        payload = app.get_state(THREAD).tasks[0].interrupts[0].value
        assert isinstance(payload, dict)
    finally:
        conn.close()
