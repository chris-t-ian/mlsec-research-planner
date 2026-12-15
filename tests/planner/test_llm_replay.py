"""LLM record/replay cache (demo mode): offline, the provider call is a fake."""

from __future__ import annotations

import dataclasses
import socket
import sqlite3
import threading
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from planner_fakes import _counter
from pydantic import BaseModel, SecretStr

from mlsec_planner.agent.planner.llm_client import (
    GuardedReplayMissError,
    guarded_call,
    structured_client,
    tool_client,
)
from mlsec_planner.config import Settings
from mlsec_planner.contracts import CONTRACTS_VERSION
from mlsec_planner.llm import (
    REPLAY_MISS_MESSAGE,
    LLMCallError,
    ReplayChatOpenAI,
    ReplayMissError,
    _build,
    get_tool_calling_llm,
)
from mlsec_planner.llm_replay import STORE_FILE, ReplayStore, ReplayStoreError, request_key

API_KEY = "sk-or-v1-supersecret-test-key-0123456789"


class Answer(BaseModel):
    verdict: str
    n: int


class Other(BaseModel):
    verdict: str


@tool
def search(query: str) -> str:
    """Search papers."""
    return query


class Provider:
    """Stands in for the network: counts calls, answers from a script."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[BaseMessage], dict[str, Any]]] = []

    def __call__(
        self,
        chat: ChatOpenAI,
        messages: list[BaseMessage],
        stop: Any = None,
        run_manager: Any = None,
        **kw: Any,
    ) -> ChatResult:
        self.calls.append((chat.model_name, list(messages), kw))
        tools = kw.get("tools") or []
        name = tools[0]["function"]["name"] if tools else None
        if name == "search":
            call = {"name": "search", "args": {"query": "membership inference"}, "id": "call_1"}
        elif name:
            call = {"name": name, "args": {"verdict": "partially done", "n": 3}, "id": "call_2"}
        else:
            call = None
        msg = AIMessage(
            content="" if call else "plain text",
            tool_calls=[call] if call else [],
            id=f"run-{len(self.calls)}",
            usage_metadata={"input_tokens": 120, "output_tokens": 30, "total_tokens": 150},
            response_metadata={"model_name": chat.model_name, "token_usage": {"total_tokens": 150}},
        )
        return ChatResult(generations=[ChatGeneration(message=msg)])


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Provider:
    p = Provider()

    def fake(
        self: ChatOpenAI, messages: Any, stop: Any = None, run_manager: Any = None, **kw: Any
    ) -> ChatResult:
        return p(self, messages, stop, run_manager, **kw)

    monkeypatch.setattr(ChatOpenAI, "_generate", fake)
    return p


def settings_for(tmp_path: Path, mode: str, key: str | None = API_KEY) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        openrouter_api_key=SecretStr(key) if key else None,
        llm={"replay_mode": mode},
        paths={"cache_dir": tmp_path},
    )


def ask(settings: Settings, user: str = "idea", role: str = "main", schema: Any = Answer) -> Any:
    client = structured_client(settings, role)  # type: ignore[arg-type]
    return client.llm.invoke_structured(schema, "system", user)


def db_rows(tmp_path: Path) -> int:
    with sqlite3.connect(tmp_path / STORE_FILE) as conn:
        return conn.execute("SELECT COUNT(*) FROM llm_replay").fetchone()[0]


# ------------------------------------------------------------------ record then replay


@pytest.mark.parametrize("role", ["main", "judge", "critic"])
def test_structured_record_then_replay_is_identical(
    tmp_path: Path, provider: Provider, role: str
) -> None:
    recorded, usage = ask(settings_for(tmp_path, "record"), role=role)
    assert len(provider.calls) == 1 and usage.total_tokens == 150
    replayed, _ = ask(settings_for(tmp_path, "replay"), role=role)
    assert replayed == recorded == Answer(verdict="partially done", n=3)
    assert len(provider.calls) == 1  # replay never reached the provider


def test_tool_calls_record_then_replay_are_identical(tmp_path: Path, provider: Provider) -> None:
    msgs = [SystemMessage(content="s"), HumanMessage(content="find papers")]
    rec = tool_client(settings_for(tmp_path, "record"), "main", [search]).llm.invoke_messages(msgs)
    rep = tool_client(settings_for(tmp_path, "replay"), "main", [search]).llm.invoke_messages(msgs)
    assert (
        rec.tool_calls
        == rep.tool_calls
        == [
            {
                "name": "search",
                "args": {"query": "membership inference"},
                "id": "call_1",
                "type": "tool_call",
            }
        ]
    )
    assert rep.content == rec.content
    assert len(provider.calls) == 1


def test_parse_retry_turn_replays_exactly(tmp_path: Path, provider: Provider) -> None:
    """A retry sends other messages (feedback), so it keys on its own request."""
    first = [SystemMessage(content="s"), HumanMessage(content="u")]
    retry = [*first, HumanMessage(content="Your previous answer was rejected: n. Answer again")]
    rec = settings_for(tmp_path, "record")
    llm = _build("test/m-1", rec).bind(  # same chat, two requests
        tools=[{"type": "function", "function": {"name": "search", "parameters": {}}}]
    )
    llm.invoke(first)
    llm.invoke(retry)
    assert db_rows(tmp_path) == 2
    rep = _build("test/m-1", settings_for(tmp_path, "replay")).bind(
        tools=[{"type": "function", "function": {"name": "search", "parameters": {}}}]
    )
    assert rep.invoke(retry).tool_calls and rep.invoke(first).tool_calls


# ------------------------------------------------------------------ miss


def test_miss_raises_friendly_typed_error(tmp_path: Path, provider: Provider) -> None:
    with pytest.raises(ReplayMissError) as info:
        ask(settings_for(tmp_path, "replay"))
    err = info.value
    assert isinstance(err, LLMCallError)
    assert str(err) == REPLAY_MISS_MESSAGE == "This step was not recorded for demo mode."
    assert provider.calls == []
    text = str(err) + repr(err)
    assert "system" not in text and API_KEY not in text and "Traceback" not in text


def test_miss_through_guarded_call_keeps_type(tmp_path: Path, provider: Provider) -> None:
    deps = dataclasses.replace(
        structured_client(settings_for(tmp_path, "replay"), "main"), count_tokens=_counter
    )
    with pytest.raises(GuardedReplayMissError) as info:
        guarded_call({"budget_usd": 5.0}, deps, "judge", Answer, "system", "user")  # type: ignore[typeddict-item]
    assert isinstance(info.value, ReplayMissError)
    assert info.value.llm_calls[0].usd == 0.0  # the attempt is recorded, at no cost
    assert str(info.value) == REPLAY_MISS_MESSAGE


@pytest.mark.parametrize(
    "change",
    ["user", "system", "schema", "role_model", "contracts", "tools", "temperature"],
)
def test_any_input_change_misses(tmp_path: Path, provider: Provider, change: str) -> None:
    base = settings_for(tmp_path, "record")
    ask(base)
    rep = settings_for(tmp_path, "replay")
    if change == "user":
        run = lambda: ask(rep, user="another idea")  # noqa: E731
    elif change == "schema":
        run = lambda: ask(rep, schema=Other)  # noqa: E731
    elif change == "role_model":  # judge model differs from main
        assert rep.models.judge != rep.models.main
        run = lambda: ask(rep, role="judge")  # noqa: E731
    elif change == "temperature":
        hot = rep.model_copy(update={"llm": rep.llm.model_copy(update={"temperature": 0.7})})
        run = lambda: ask(hot)  # noqa: E731
    elif change == "system":
        run = lambda: structured_client(rep, "main").llm.invoke_structured(Answer, "other", "idea")  # noqa: E731
    elif change == "contracts":
        chat = _build(rep.models.main, rep)
        assert isinstance(chat, ReplayChatOpenAI)
        chat.replay_contracts_version = "9.9.9"
        run = lambda: ReplayChatOpenAI.with_structured_output(  # noqa: E731
            chat, Answer, method="function_calling", include_raw=True
        ).invoke([SystemMessage(content="system"), HumanMessage(content="idea")])
    else:  # tools
        run = lambda: tool_client(rep, "main", [search]).llm.invoke_messages(  # noqa: E731
            [SystemMessage(content="system"), HumanMessage(content="idea")]
        )
    with pytest.raises(ReplayMissError):
        run()
    # the unchanged request still hits
    assert ask(rep)[0] == Answer(verdict="partially done", n=3)


def test_request_key_fields() -> None:
    m = [HumanMessage(content="a")]
    base = request_key("m", m, {"t": 0}, "1")
    assert base == request_key("m", [HumanMessage(content="a", id="x")], {"t": 0}, "1")
    assert base != request_key("m2", m, {"t": 0}, "1")
    assert base != request_key("m", m, {"t": 1}, "1")
    assert base != request_key("m", m, {"t": 0}, "2")
    assert base != request_key("m", [AIMessage(content="a")], {"t": 0}, "1")
    with_call = AIMessage(content="", tool_calls=[{"name": "x", "args": {"a": 1}, "id": "1"}])
    other_args = AIMessage(content="", tool_calls=[{"name": "x", "args": {"a": 2}, "id": "1"}])
    assert request_key("m", [with_call], {}, "1") != request_key("m", [other_args], {}, "1")


def test_random_spotlight_boundary_does_not_change_the_key() -> None:
    def msg(b: str) -> list[BaseMessage]:
        return [HumanMessage(content=f'<<SRC-{b} kind="idea">>\ntext\n<<END-{b}>>')]

    assert request_key("m", msg("a1b2c3d4"), {}, "1") == request_key("m", msg("0f9e8d7c"), {}, "1")
    other = [HumanMessage(content='<<SRC-a1b2c3d4 kind="idea">>\nDIFFERENT\n<<END-a1b2c3d4>>')]
    assert request_key("m", msg("a1b2c3d4"), {}, "1") != request_key("m", other, {}, "1")


# ------------------------------------------------------------------ offline, budget, off, secrets


def test_replay_makes_no_network_call_and_needs_no_key(
    tmp_path: Path, provider: Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    ask(settings_for(tmp_path, "record"))

    def no_network(*a: Any, **k: Any) -> None:
        raise AssertionError("network access in replay mode")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    keyless = settings_for(tmp_path, "replay", key=None)
    assert ask(keyless)[0] == Answer(verdict="partially done", n=3)
    chat = _build("x/y-1", keyless)
    with pytest.raises(ReplayMissError):  # a miss does not fall through to the network either
        chat.invoke("never recorded")
    with pytest.raises(ReplayMissError):
        list(chat.stream("never recorded"))
    assert len(provider.calls) == 1


def test_record_still_needs_the_key(tmp_path: Path) -> None:
    from mlsec_planner.llm import LLMConfigError

    with pytest.raises(LLMConfigError):
        _build("x/y-1", settings_for(tmp_path, "record", key=None))


def test_replay_reports_zero_usage_and_zero_cost(tmp_path: Path, provider: Provider) -> None:
    rec_deps = dataclasses.replace(
        structured_client(settings_for(tmp_path, "record"), "main"), count_tokens=_counter
    )
    state: Any = {"budget_usd": 5.0}
    _, rec_calls = guarded_call(state, rec_deps, "judge", Answer, "system", "user")
    assert rec_calls[0].tokens_in == 120 and rec_calls[0].usd > 0  # record: guard unchanged

    rep_deps = dataclasses.replace(
        structured_client(settings_for(tmp_path, "replay"), "main"), count_tokens=_counter
    )
    out, calls = guarded_call(state, rep_deps, "judge", Answer, "system", "user")
    assert out == Answer(verdict="partially done", n=3)
    assert [(c.tokens_in, c.tokens_out, c.usd) for c in calls] == [(0, 0, 0.0)]
    entry = ReplayStore(tmp_path / STORE_FILE).entries()[0]
    assert (entry.input_tokens, entry.output_tokens, entry.total_tokens) == (120, 30, 150)


def test_record_keeps_the_budget_guard(tmp_path: Path, provider: Provider) -> None:
    from mlsec_planner.agent.planner.llm_client import BudgetExceeded

    deps = dataclasses.replace(
        structured_client(settings_for(tmp_path, "record"), "main"), count_tokens=_counter
    )
    with pytest.raises(BudgetExceeded):
        guarded_call({"budget_usd": 0.0001}, deps, "judge", Answer, "system", "user")  # type: ignore[typeddict-item]
    assert provider.calls == []


def test_off_mode_stores_nothing(tmp_path: Path, provider: Provider) -> None:
    s = settings_for(tmp_path, "off")
    assert not isinstance(_build("x/y-1", s), ReplayChatOpenAI)
    ask(s)
    assert len(provider.calls) == 1
    assert list(tmp_path.iterdir()) == []


def test_default_mode_is_off() -> None:
    assert Settings(_env_file=None).llm.replay_mode == "off"  # type: ignore[call-arg]


def test_key_and_headers_are_never_stored(tmp_path: Path) -> None:
    store = ReplayStore(tmp_path / STORE_FILE)
    msg = AIMessage(
        content="answer",
        tool_calls=[{"name": "search", "args": {"query": "q"}, "id": "c1"}],
        usage_metadata={"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
        response_metadata={
            "model_name": "a/m-1",
            "finish_reason": "stop",
            "authorization": f"Bearer {API_KEY}",
            "headers": {"Authorization": f"Bearer {API_KEY}", "x-api-key": API_KEY},
            "api_key": API_KEY,
        },
    )
    store.put("k", "a/m-1", "main", msg)
    with sqlite3.connect(tmp_path / STORE_FILE) as conn:
        raw = conn.execute("SELECT message FROM llm_replay").fetchone()[0]
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    blob = b"".join(p.read_bytes() for p in tmp_path.iterdir())
    for needle in (API_KEY.encode(), b"Bearer", b"uthorization", b"x-api-key", b"api_key"):
        assert needle not in blob
    import json

    stored = json.loads(raw)["data"]
    assert set(stored["response_metadata"]) <= {"model_name", "finish_reason"}
    assert stored["content"] == "answer"
    assert store.get("k").tool_calls[0]["name"] == "search"  # type: ignore[union-attr]


class _Handler:
    """Callback handler that asks for streaming (on_llm_new_token), like LangGraph messages."""

    def __init__(self) -> None:
        self.tokens: list[str] = []

    def __getattr__(self, name: str) -> Any:
        return lambda *a, **k: None

    raise_error = False
    run_inline = True

    def on_llm_new_token(self, token: str, **kwargs: Any) -> None:
        self.tokens.append(token)


def _all_paths(chat: Any, prompt: str) -> list[Any]:
    import asyncio

    h = _Handler()

    async def a() -> list[Any]:
        chunks = [c async for c in chat.astream(prompt)]
        return [await chat.ainvoke(prompt), *chunks]

    out = [chat.invoke(prompt), *list(chat.stream(prompt))]
    out.append(chat.invoke(prompt, config={"callbacks": [h]}))
    out.extend(asyncio.run(a()))
    return out


def test_every_call_path_is_recorded_and_replayed(
    tmp_path: Path, provider: Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_stream(*a: Any, **k: Any) -> Any:
        raise AssertionError("provider streaming reached")

    async def agen(
        self: Any, messages: Any, stop: Any = None, run_manager: Any = None, **kw: Any
    ) -> ChatResult:
        return provider(self, messages, stop, run_manager, **kw)

    monkeypatch.setattr(ChatOpenAI, "_astream", no_stream)
    monkeypatch.setattr(ChatOpenAI, "_stream", no_stream)
    monkeypatch.setattr(ChatOpenAI, "_agenerate", agen)
    rec = _build("a/m-1", settings_for(tmp_path, "record"))
    out = _all_paths(rec, "hello")
    assert all(getattr(m, "content", None) == "plain text" for m in out)
    assert db_rows(tmp_path) == 1  # every path used the same key and was recorded
    calls = len(provider.calls)
    assert calls >= 5

    rep = _build("a/m-1", settings_for(tmp_path, "replay", key=None))
    out = _all_paths(rep, "hello")
    assert all(getattr(m, "content", None) == "plain text" for m in out)
    assert len(provider.calls) == calls  # no provider call in replay


def test_fallback_model_goes_through_the_store(tmp_path: Path, provider: Provider) -> None:
    s = settings_for(tmp_path, "record")
    llm = get_tool_calling_llm("main", [search], s, model="primary/x-20260101")
    llm.invoke_messages([HumanMessage(content="q")])
    models = {e.model for e in ReplayStore(tmp_path / STORE_FILE).entries()}
    assert models == {"primary/x-20260101"}
    rep = get_tool_calling_llm(
        "main", [search], settings_for(tmp_path, "replay"), "primary/x-20260101"
    )
    assert rep.invoke_messages([HumanMessage(content="q")]).tool_calls


# ------------------------------------------------------------------ store


def test_concurrent_record_writes(tmp_path: Path) -> None:
    store = ReplayStore(tmp_path / STORE_FILE)
    errors: list[BaseException] = []

    def work(i: int) -> None:
        try:
            for j in range(10):
                store.put(f"k{i}-{j}", "m", "main", AIMessage(content=f"{i}-{j}"))
                store.put("shared", "m", "main", AIMessage(content=f"s{i}"))  # same key
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert db_rows(tmp_path) == 8 * 10 + 1
    got = store.get("k3-4")
    assert got is not None and got.content == "3-4"
    assert store.get("shared") is not None


def test_stress_concurrent_writes_two_instances(tmp_path: Path) -> None:
    path = tmp_path / STORE_FILE
    stores = [ReplayStore(path), ReplayStore(path)]  # second instance, same file
    errors: list[BaseException] = []

    def work(i: int) -> None:
        store = stores[i % 2]
        try:
            for j in range(50):
                store.put(f"k{i}-{j}", "m", "main", AIMessage(content=f"{i}-{j}"))
                assert store.get(f"k{i}-{j}") is not None
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert db_rows(tmp_path) == 16 * 50


def test_persistent_lock_raises_typed_error(tmp_path: Path) -> None:
    path = tmp_path / STORE_FILE
    store = ReplayStore(path, busy_timeout_s=0.05, retries=2, backoff_s=0.01)
    store.put("k0", "m", "main", AIMessage(content="x"))  # file and schema exist
    blocker = sqlite3.connect(path, timeout=1, isolation_level=None)
    blocker.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(ReplayStoreError):
            store.put("k1", "m", "main", AIMessage(content="y"))
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()
    store.put("k1", "m", "main", AIMessage(content="y"))  # recovers once unlocked
    assert db_rows(tmp_path) == 2


def test_failed_recording_is_logged_not_silent(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    class Broken(ReplayStore):
        def put(self, *a: Any, **k: Any) -> None:
            raise ReplayStoreError("locked")

    llm = ReplayChatOpenAI(
        model="m",
        api_key=SecretStr("k"),
        replay_mode="record",
        replay_store=Broken(tmp_path / STORE_FILE),
        replay_role="main",
    )
    result = ChatResult(generations=[ChatGeneration(message=AIMessage(content="ok"))])
    with caplog.at_level("ERROR"):
        llm._record("key", result)
    assert any("FAILED" in r.getMessage() for r in caplog.records)


def test_failed_recording_log_has_no_key_or_message_content(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    secret = "sk-or-SECRET-KEY-VALUE-123"
    content = "PRIVATE-MODEL-ANSWER-TEXT"

    class Broken(ReplayStore):
        def put(self, *a: Any, **k: Any) -> None:
            raise ReplayStoreError("locked")

    llm = ReplayChatOpenAI(
        model="m",
        api_key=SecretStr(secret),
        replay_mode="record",
        replay_store=Broken(tmp_path / STORE_FILE),
        replay_role="main",
    )
    result = ChatResult(generations=[ChatGeneration(message=AIMessage(content=content))])
    with caplog.at_level("ERROR"):
        returned = llm._record("key", result)
    assert returned is None  # nothing raised, nothing swallowed into the return value
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert errors
    fmt = logging.Formatter()
    for record in errors:
        text = record.getMessage() + "\n" + fmt.format(record)
        assert record.exc_info is not None and "ReplayStoreError" in text
        assert secret not in text and content not in text
    assert secret not in caplog.text and content not in caplog.text


def test_replay_of_a_missing_or_empty_store_is_a_miss(tmp_path: Path) -> None:
    assert ReplayStore(tmp_path / "none.sqlite3").get("k") is None
    assert ReplayStore(tmp_path / "none.sqlite3").entries() == []
    (tmp_path / "empty.sqlite3").write_bytes(b"")
    assert ReplayStore(tmp_path / "empty.sqlite3").get("k") is None


def test_contracts_version_is_part_of_the_default() -> None:
    chat = ReplayChatOpenAI(model="x/y-1", api_key=SecretStr("k"), replay_mode="off")
    assert chat.replay_contracts_version == CONTRACTS_VERSION


# ------------------------------------------------------------------ scripts/llm_cache_info.py


def test_cache_info_script_is_read_only_and_prints_no_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import importlib.util

    from mlsec_planner.config import PROJECT_ROOT

    spec = importlib.util.spec_from_file_location(
        "llm_cache_info", PROJECT_ROOT / "scripts" / "llm_cache_info.py"
    )
    assert spec and spec.loader
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    db = tmp_path / STORE_FILE
    assert script.main(["--db", str(db)]) == 1  # missing: reported, not created
    assert not db.exists()
    store = ReplayStore(db)
    usage = {"input_tokens": 5, "output_tokens": 2, "total_tokens": 7}
    store.put("k1", "a/m-1", "main", AIMessage(content="SECRET-ANSWER", usage_metadata=usage))
    store.put("k2", "a/m-1", "main", AIMessage(content="x", usage_metadata=usage))
    store.put("k3", "b/m-2", "judge", AIMessage(content="y"))
    before = db.read_bytes()
    assert script.main(["--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert "a/m-1 | main | 2 | 10 | 4 | 14" in out
    assert "b/m-2 | judge | 1 | 0 | 0 | 0" in out
    assert "TOTAL | | 3 | 10 | 4 | 14" in out
    assert "SECRET-ANSWER" not in out and "k1" not in out
    assert db.read_bytes() == before
