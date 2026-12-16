"""Per-run occurrence count in the replay key: the same request twice in one run is two
recorded entries, replayed in order. Offline: the provider is a fake."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import contract_factories as f
import planner_fakes as pf
import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_openai import ChatOpenAI
from langgraph.types import Command
from pydantic import SecretStr

from mlsec_planner.agent.planner.builder import build_graph, initial_state
from mlsec_planner.agent.planner.checkpoint import make_checkpointer
from mlsec_planner.agent.planner.deps import (
    BudgetGuardDeps,
    CriticDeps,
    DesignerDeps,
    Gate1Deps,
    Gate2Deps,
    GraphDeps,
    JudgeContextDeps,
    JudgeDeps,
    LiteratureWorkerDeps,
    MergeDeps,
    PlannerDeps,
    WriterDeps,
)
from mlsec_planner.agent.planner.llm_client import tool_client
from mlsec_planner.agent.planner.worker_tools import worker_tools
from mlsec_planner.config import Settings
from mlsec_planner.contracts import Gate1Decision, RunStatus, SearchResponse, Source, Verdict
from mlsec_planner.events import NullSink
from mlsec_planner.llm import ReplayMissError, _build, open_run_store
from mlsec_planner.llm_replay import (
    STORE_FILE,
    ReplayStore,
    RunReplayStore,
    StagedReplayStore,
    commit_staged,
    occurrence_key,
    request_key,
)

REQ = [HumanMessage(content="same request")]


def settings_for(tmp_path: Path, mode: str) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        openrouter_api_key=SecretStr("sk-test"),
        llm={"replay_mode": mode},
        paths={"cache_dir": tmp_path},
    )


class Numbered:
    """Fake provider: answer i is "answer i"; `fail` attempts raise first."""

    def __init__(self, fail: int = 0) -> None:
        self.calls = 0
        self.fail = fail

    def __call__(self, chat: ChatOpenAI, messages: Any, *a: Any, **kw: Any) -> ChatResult:
        if self.fail:
            self.fail -= 1
            raise ConnectionError("provider down")
        self.calls += 1
        msg = AIMessage(content=f"answer {self.calls}")
        return ChatResult(generations=[ChatGeneration(message=msg)])


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Numbered:
    p = Numbered()
    monkeypatch.setattr(
        ChatOpenAI, "_generate", lambda self, messages, *a, **kw: p(self, messages, *a, **kw)
    )
    return p


def rows(tmp_path: Path) -> set[str]:
    with sqlite3.connect(tmp_path / STORE_FILE) as conn:
        return {r[0] for r in conn.execute("SELECT key FROM llm_replay")}


def record_run(tmp_path: Path, n: int) -> StagedReplayStore:
    settings = settings_for(tmp_path, "record")
    store = open_run_store(settings)
    assert isinstance(store, RunReplayStore) and isinstance(store.inner, StagedReplayStore)
    chat = _build("test/m", settings, store=store)
    for _ in range(n):
        chat.invoke(REQ)
    commit_staged(store, completed=True)
    return store


def base_key(tmp_path: Path) -> str:
    chat = _build("test/m", settings_for(tmp_path, "replay"))
    return chat._key(REQ, None, {})  # type: ignore[attr-defined]


def replay_run(tmp_path: Path, n: int) -> list[str]:
    settings = settings_for(tmp_path, "replay")
    store = open_run_store(settings)
    assert isinstance(store, RunReplayStore)
    chat = _build("test/m", settings, store=store)
    return [str(chat.invoke(REQ).content) for _ in range(n)]


# (a)
def test_same_request_twice_is_two_entries_first_under_todays_key(
    tmp_path: Path, provider: Numbered
) -> None:
    record_run(tmp_path, 2)
    expected_base = request_key("test/m", REQ, _params(tmp_path), _version())
    assert occurrence_key(expected_base, 2) != expected_base
    assert rows(tmp_path) == {expected_base, occurrence_key(expected_base, 2)}
    assert len(rows(tmp_path)) == 2
    assert base_key(tmp_path) == expected_base
    assert occurrence_key(expected_base, 1) == expected_base


def _params(tmp_path: Path) -> dict[str, Any]:
    chat = _build("test/m", settings_for(tmp_path, "replay"))
    return {
        "temperature": chat.temperature,  # type: ignore[attr-defined]
        "max_tokens": chat.max_tokens,  # type: ignore[attr-defined]
        "extra_body": chat.extra_body,  # type: ignore[attr-defined]
        "stop": None,
        "call": {},
    }


def _version() -> str:
    from mlsec_planner.contracts import CONTRACTS_VERSION

    return CONTRACTS_VERSION


# (b)
def test_replay_returns_answers_in_order(tmp_path: Path, provider: Numbered) -> None:
    record_run(tmp_path, 3)
    assert replay_run(tmp_path, 3) == ["answer 1", "answer 2", "answer 3"]
    assert provider.calls == 3  # replay made no call
    with pytest.raises(ReplayMissError):  # a 4th identical request was never recorded
        replay_run(tmp_path, 4)


# (c)
def test_failed_attempt_does_not_advance_the_count(tmp_path: Path, provider: Numbered) -> None:
    provider.fail = 1
    settings = settings_for(tmp_path, "record")
    store = open_run_store(settings)
    chat = _build("test/m", settings, store=store)
    with pytest.raises(ConnectionError):
        chat.invoke(REQ)
    chat.invoke(REQ)  # the retry that succeeds
    commit_staged(store, completed=True)  # type: ignore[arg-type]
    assert rows(tmp_path) == {base_key(tmp_path)}  # occurrence 1
    assert replay_run(tmp_path, 1) == ["answer 1"]


# (d)
def test_runs_in_one_process_each_start_at_occurrence_one(
    tmp_path: Path, provider: Numbered
) -> None:
    record_run(tmp_path, 2)
    assert replay_run(tmp_path, 2) == ["answer 1", "answer 2"]
    assert replay_run(tmp_path, 2) == ["answer 1", "answer 2"]  # second run, same process
    # a second recording run overwrites occurrence 1 and 2 again, not 3 and 4
    record_run(tmp_path, 2)
    assert len(rows(tmp_path)) == 2


# (e)
def test_store_none_and_plain_store_behave_as_before(tmp_path: Path, provider: Numbered) -> None:
    settings = settings_for(tmp_path, "record")
    chat = _build("test/m", settings)  # store=None: shared ReplayStore, plain key
    chat.invoke(REQ)
    chat.invoke(REQ)
    assert rows(tmp_path) == {base_key(tmp_path)}  # same key twice: the last answer wins
    out = _build(
        "test/m", settings_for(tmp_path, "replay"), store=ReplayStore(tmp_path / STORE_FILE)
    )
    assert out.invoke(REQ).content == "answer 2"
    assert open_run_store(settings_for(tmp_path, "off")) is None


# ------------------------------------------------------------------------- graph level


def kb(req: Any, *ids: str) -> SearchResponse:
    return SearchResponse(
        source=Source.LOCAL_KB,
        request=req,
        papers=[f.paper(i) for i in ids],
        passages=[f.passage(f"{i}#0", i, f.TEXT_A) for i in ids],
    )


def make_source() -> pf.FakeSource:
    """Round 1 finds A and B, round 2 adds C, round 3 adds nothing new."""
    rounds = [(f.PAPER_A, f.PAPER_B), (f.PAPER_A, f.PAPER_B, "local:paper_c")]

    def respond(req: Any) -> SearchResponse:
        return kb(req, *rounds[min(len(source.requests) - 1, 1)])

    source = pf.FakeSource(Source.LOCAL_KB, respond)
    return source


class WorkerProvider:
    """First request of a round (last message is the user message) searches with a query
    that changes per occurrence; the follow-up after the tool result gives the final answer."""

    def __init__(self) -> None:
        self.first = 0
        self.calls = 0

    def __call__(self, chat: ChatOpenAI, messages: list[BaseMessage], *a: Any, **kw: Any) -> Any:
        self.calls += 1
        if isinstance(messages[-1], HumanMessage):
            self.first += 1
            msg = pf.tool_call("search_local_kb", {"query": f"round {self.first}"}, "c1")
        else:
            msg = pf.final_answer()
        return ChatResult(generations=[ChatGeneration(message=msg)])


def run_graph(tmp_path: Path, mode: str, tag: str, provider: WorkerProvider) -> dict[str, Any]:
    base = settings_for(tmp_path, mode)
    planner_cfg = base.planner.model_copy(
        update={"saturation_min_new_papers": 1, "design_enabled": False}
    )
    settings = base.model_copy(update={"planner": planner_cfg})
    store = open_run_store(settings)
    tools = worker_tools([make_source()])
    worker_llm = tool_client(settings, "main", tools, store=store)
    planner, _ = pf.llm_deps(
        [pf.structured_reply(f.plan_out(sub_questions=[f.sub_question("q1")]))]
    )
    judgement = f.novelty_out(
        verdict=Verdict.PARTIALLY_DONE,
        closest_work=[
            f.closest_work_data(quotes=[{"passage_id": f"{f.PAPER_A}#0", "quote": f.QUOTE_A}])
        ],
    )
    judge, _ = pf.llm_deps([pf.structured_reply(judgement)])
    saver = make_checkpointer(tmp_path / f"cp-{tag}.sqlite")
    sink = NullSink()
    deps = GraphDeps(
        planner=PlannerDeps(settings, planner, sink, prompts=pf.PROMPTS),
        gate1=Gate1Deps(sink),
        literature_worker=LiteratureWorkerDeps(
            settings, worker_llm, [make_source()], sink, prompts=pf.PROMPTS
        ),
        merge=MergeDeps(settings, sink),
        judge_context=JudgeContextDeps(settings, sink),
        judge=JudgeDeps(settings, judge, sink, prompts=pf.PROMPTS),
        designer=DesignerDeps(settings, judge, sink),
        critic=CriticDeps(settings, judge, sink),
        gate2=Gate2Deps(sink),
        writer=WriterDeps(settings, sink),
        budget_guard=BudgetGuardDeps(settings, sink, worker_llm, judge, prompts=pf.PROMPTS),
        checkpointer=saver,
    )
    graph = build_graph(deps)
    cfg = {"configurable": {"thread_id": tag}}
    graph.invoke(initial_state(settings, run_id=tag, idea="idea", budget_usd=0.15), cfg)
    final = graph.invoke(Command(resume=Gate1Decision(action="continue")), cfg)
    saver.conn.close()
    if store is not None:
        commit_staged(store, completed=final["status"] == RunStatus.COMPLETED)
    return final  # type: ignore[no-any-return]


def test_graph_two_literature_rounds_record_then_replay_has_no_miss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prov = WorkerProvider()
    monkeypatch.setattr(
        ChatOpenAI, "_generate", lambda self, messages, *a, **kw: prov(self, messages, *a, **kw)
    )
    recorded = run_graph(tmp_path, "record", "rec", prov)
    assert recorded["status"] == RunStatus.COMPLETED
    assert recorded["literature"].rounds >= 2  # the same first request went out each round
    calls = prov.calls
    replayed = run_graph(tmp_path, "replay", "rep", prov)  # a miss would raise or fail the run
    assert replayed["status"] == RunStatus.COMPLETED
    assert prov.calls == calls  # replay reached no provider
    assert replayed["literature"].rounds == recorded["literature"].rounds
    # a replay miss inside a worker is reported as an error in its findings, not raised
    assert [x.model_dump() for x in replayed["findings"]] == [
        x.model_dump() for x in recorded["findings"]
    ]
    assert len(replayed["llm_calls"]) == len(recorded["llm_calls"])
    assert [p.paper_id for p in replayed["literature"].papers] == [
        p.paper_id for p in recorded["literature"].papers
    ]
