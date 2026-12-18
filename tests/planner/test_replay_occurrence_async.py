"""Occurrence keys of the replay store through the async path, under concurrency, and per run
at graph-wiring level. Offline: the provider is a fake."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from mlsec_planner.agent.planner.wiring import build_graph_deps
from mlsec_planner.config import Settings
from mlsec_planner.events import NullSink
from mlsec_planner.llm import ReplayMissError, _build, open_run_store
from mlsec_planner.llm_replay import STORE_FILE, RunReplayStore, commit_staged

REQ = [HumanMessage(content="same request")]


def settings_for(tmp_path: Path, mode: str) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        openrouter_api_key=SecretStr("sk-test"),
        llm={"replay_mode": mode},
        paths={"cache_dir": tmp_path},
    )


class AsyncNumbered:
    """Fake async provider: answer i is "answer i". `yield_first` lets other tasks run
    between the request and its answer (concurrent workers)."""

    def __init__(self, yield_first: bool = False) -> None:
        self.calls = 0
        self.yield_first = yield_first

    async def __call__(self, *a: Any, **kw: Any) -> ChatResult:
        if self.yield_first:
            await asyncio.sleep(0)
        self.calls += 1
        msg = AIMessage(content=f"answer {self.calls}")
        return ChatResult(generations=[ChatGeneration(message=msg)])


def patch_async(monkeypatch: pytest.MonkeyPatch, p: AsyncNumbered) -> None:
    async def fake(self: ChatOpenAI, messages: Any, *a: Any, **kw: Any) -> ChatResult:
        return await p()

    monkeypatch.setattr(ChatOpenAI, "_agenerate", fake)


def rows(tmp_path: Path) -> int:
    with sqlite3.connect(tmp_path / STORE_FILE) as conn:
        return int(conn.execute("SELECT count(*) FROM llm_replay").fetchone()[0])


async def record_async(tmp_path: Path, n: int, *, concurrent: bool) -> None:
    settings = settings_for(tmp_path, "record")
    store = open_run_store(settings)
    chat = _build("test/m", settings, store=store)
    if concurrent:
        await asyncio.gather(*(chat.ainvoke(REQ) for _ in range(n)))
    else:
        for _ in range(n):
            await chat.ainvoke(REQ)
    commit_staged(store, completed=True)  # type: ignore[arg-type]


async def replay_async(tmp_path: Path, n: int) -> list[str]:
    settings = settings_for(tmp_path, "replay")
    store = open_run_store(settings)
    chat = _build("test/m", settings, store=store)
    return [str((await chat.ainvoke(REQ)).content) for _ in range(n)]


def test_async_sequential_occurrences_replay_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    patch_async(monkeypatch, AsyncNumbered())
    asyncio.run(record_async(tmp_path, 3, concurrent=False))
    assert rows(tmp_path) == 3
    assert asyncio.run(replay_async(tmp_path, 3)) == ["answer 1", "answer 2", "answer 3"]
    with pytest.raises(ReplayMissError):
        asyncio.run(replay_async(tmp_path, 4))


def test_async_replay_of_a_sync_recording_and_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sync and async share one key scheme: a sync recording replays through the async path."""
    p = AsyncNumbered()
    monkeypatch.setattr(
        ChatOpenAI,
        "_generate",
        lambda self, messages, *a, **kw: ChatResult(
            generations=[ChatGeneration(message=AIMessage(content=f"sync {len(messages)}"))]
        ),
    )
    settings = settings_for(tmp_path, "record")
    store = open_run_store(settings)
    chat = _build("test/m", settings, store=store)
    chat.invoke(REQ)
    chat.invoke(REQ)
    commit_staged(store, completed=True)  # type: ignore[arg-type]
    assert asyncio.run(replay_async(tmp_path, 2)) == ["sync 1", "sync 1"]
    assert rows(tmp_path) == 2
    assert p.calls == 0


def test_concurrent_identical_requests_each_get_their_own_occurrence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Parallel identical requests of one run (e.g. literature workers via Send) must be
    recorded as distinct occurrences and replay without a miss."""
    patch_async(monkeypatch, AsyncNumbered(yield_first=True))
    asyncio.run(record_async(tmp_path, 3, concurrent=True))
    assert rows(tmp_path) == 3
    assert sorted(asyncio.run(replay_async(tmp_path, 3))) == ["answer 1", "answer 2", "answer 3"]


def test_threaded_identical_requests_each_get_their_own_occurrence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sync nodes fanned out by Send run in threads: same guarantee through invoke()."""
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    lock = threading.Lock()
    calls = 0

    def fake(self: ChatOpenAI, messages: Any, *a: Any, **kw: Any) -> ChatResult:
        nonlocal calls
        time.sleep(0.01)
        with lock:
            calls += 1
            n = calls
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=f"answer {n}"))])

    monkeypatch.setattr(ChatOpenAI, "_generate", fake)
    settings = settings_for(tmp_path, "record")
    store = open_run_store(settings)
    chat = _build("test/m", settings, store=store)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: chat.invoke(REQ), range(4)))
    commit_staged(store, completed=True)  # type: ignore[arg-type]
    assert rows(tmp_path) == 4
    out = _build(
        "test/m",
        settings_for(tmp_path, "replay"),
        store=open_run_store(settings_for(tmp_path, "replay")),
    )
    assert sorted(str(out.invoke(REQ).content) for _ in range(4)) == [
        f"answer {i}" for i in range(1, 5)
    ]


# ------------------------------------------------------------ wiring: one store per run


class Spy:
    class Infra:
        def close(self) -> None:
            pass

    def infra_factory(self, settings: Settings) -> Spy.Infra:
        return Spy.Infra()

    def clients_factory(self, infra: Any, retrieval: Any, sources: Any) -> dict[Any, Any]:
        import planner_fakes as pf

        from mlsec_planner.contracts import Source

        return {s: pf.FakeSource(s, lambda r: None) for s in Source}


def test_each_run_wired_with_its_own_store_starts_at_occurrence_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    counter = {"n": 0}

    def numbered(self: ChatOpenAI, messages: Any, *a: Any, **kw: Any) -> ChatResult:
        counter["n"] += 1
        msg = AIMessage(content=f"answer {counter['n']}")
        return ChatResult(generations=[ChatGeneration(message=msg)])

    monkeypatch.setattr(ChatOpenAI, "_generate", numbered)
    rec = settings_for(tmp_path, "record")
    store = open_run_store(rec)
    spy = Spy()
    wiring = build_graph_deps(
        rec,
        NullSink(),
        tmp_path / "r.sqlite",
        None,
        replay_store=store,
        infra_factory=spy.infra_factory,
        clients_factory=spy.clients_factory,  # type: ignore[arg-type]
    )
    worker = wiring.deps.literature_worker.llm.llm
    worker.invoke_messages(REQ)
    worker.invoke_messages(REQ)
    wiring.close()
    commit_staged(store, completed=True)  # type: ignore[arg-type]

    def replay_run(tag: str, n: int) -> list[str]:
        settings = settings_for(tmp_path, "replay")
        run_store = open_run_store(settings)
        assert isinstance(run_store, RunReplayStore)
        w = build_graph_deps(
            settings,
            NullSink(),
            tmp_path / f"{tag}.sqlite",
            None,
            replay_store=run_store,
            infra_factory=spy.infra_factory,
            clients_factory=spy.clients_factory,  # type: ignore[arg-type]
        )
        try:
            return [
                str(w.deps.literature_worker.llm.llm.invoke_messages(REQ).content) for _ in range(n)
            ]
        finally:
            w.close()

    assert replay_run("a", 2) == ["answer 1", "answer 2"]
    assert replay_run("b", 2) == ["answer 1", "answer 2"]  # run 2 starts at occurrence 1 again
    assert counter["n"] == 2  # replay never reached the provider
