"""Langfuse tracing (src/mlsec_planner/tracing.py): offline, spans go to an in-memory exporter."""

from __future__ import annotations

import socket
from typing import Any, TypedDict

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.graph import END, START, StateGraph
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr

from mlsec_planner import tracing
from mlsec_planner.config import Settings, get_settings
from mlsec_planner.tracing import (
    REDACTED,
    RunTracer,
    disabled_reason,
    make_run_tracer,
    mask_payload,
    mask_span_attributes,
    secret_values,
)

OPENROUTER_KEY = "sk-or-v1-0123456789abcdef"
DEMO_PASSWORD = "correct-horse-battery"


def traced_settings(public_key: str = "pk-lf-test", **tracing_update: Any) -> Settings:
    """Langfuse keeps ONE client per public key (with the exporter of its first creation):
    tests that export use their own key."""
    base = get_settings()
    return base.model_copy(
        update={
            "langfuse_public_key": public_key,
            "langfuse_secret_key": SecretStr("sk-lf-test-secret"),
            "openrouter_api_key": SecretStr(OPENROUTER_KEY),
            "demo_password": SecretStr(DEMO_PASSWORD),
            "tracing": base.tracing.model_copy(
                update={"enabled": True, "base_url": "http://127.0.0.1:9", **tracing_update}
            ),
            "llm": base.llm.model_copy(update={"replay_mode": "off"}),
            "sources": base.sources.model_copy(update={"demo_mode": False}),
        }
    )


def test_test_session_has_tracing_off() -> None:
    """conftest forces TRACING__ENABLED=false: no test may export to Langfuse Cloud."""
    assert get_settings().tracing.enabled is False
    assert make_run_tracer(get_settings()) is None


def test_disabled_reasons() -> None:
    on = traced_settings()
    assert disabled_reason(on) is None
    off = on.model_copy(update={"tracing": on.tracing.model_copy(update={"enabled": False})})
    assert "tracing.enabled" in (disabled_reason(off) or "")
    replay = on.model_copy(update={"llm": on.llm.model_copy(update={"replay_mode": "replay"})})
    assert disabled_reason(replay) == "demo mode is offline"
    demo = on.model_copy(update={"sources": on.sources.model_copy(update={"demo_mode": True})})
    assert disabled_reason(demo) == "demo mode is offline"
    no_key = on.model_copy(update={"langfuse_public_key": None})
    assert "LANGFUSE" in (disabled_reason(no_key) or "")
    empty = on.model_copy(update={"langfuse_secret_key": SecretStr("")})
    assert disabled_reason(empty) == "LANGFUSE_SECRET_KEY is empty"
    for settings in (off, replay, demo, no_key, empty):
        assert make_run_tracer(settings) is None


def test_mask_payload_nested_and_exact_secrets() -> None:
    secrets = secret_values(traced_settings())
    assert OPENROUTER_KEY in secrets and DEMO_PASSWORD in secrets
    data = {
        "messages": [{"content": f"key {OPENROUTER_KEY} and pw {DEMO_PASSWORD}"}],
        "tuple": ("Bearer abcdefghijkl", 3),
        "n": 1.5,
        "none": None,
    }
    out = mask_payload(data, secrets)
    text = repr(out)
    assert OPENROUTER_KEY not in text and DEMO_PASSWORD not in text
    assert "abcdefghijkl" not in text
    assert REDACTED in out["messages"][0]["content"]
    assert out["n"] == 1.5 and out["none"] is None
    assert data["messages"][0]["content"].startswith("key sk-or")  # input not mutated


def test_short_secrets_are_not_used_for_exact_masking() -> None:
    s = traced_settings().model_copy(update={"demo_password": SecretStr("abc")})
    assert "abc" not in secret_values(s)


class _S(TypedDict):
    x: str


def _graph(reply: str) -> Any:
    model = GenericFakeChatModel(messages=iter([AIMessage(content=reply)]))

    def node(state: _S) -> dict[str, str]:
        return {"x": str(model.invoke(state["x"]).content)}  # no config passed on purpose

    g = StateGraph(_S)
    g.add_node("n", node)
    g.add_edge(START, "n")
    g.add_edge("n", END)
    return g.compile()


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_a: Any, **_k: Any) -> None:
        raise OSError("network blocked in tests")

    monkeypatch.setattr(socket.socket, "connect", refuse)


def test_graph_run_is_traced_with_session_tags_and_masking(no_network: None) -> None:
    exporter = InMemorySpanExporter()
    tracer = make_run_tracer(
        traced_settings("pk-lf-test-graph"),
        tags=["eval"],
        span_exporter=exporter,
        tracer_provider=TracerProvider(),
    )
    assert tracer is not None
    config = tracer.run_config({"configurable": {"thread_id": "run-7"}}, "run-7", tags=["dev-01"])
    assert config["configurable"] == {"thread_id": "run-7"}
    out = _graph(f"leaked {OPENROUTER_KEY}").invoke({"x": "hi"}, config)
    assert OPENROUTER_KEY in out["x"]  # the run itself is unchanged
    tracer.flush()

    spans = exporter.get_finished_spans()
    assert spans, "no spans exported"
    attrs = [dict(s.attributes or {}) for s in spans]
    assert all(a.get("session.id") == "run-7" for a in attrs)
    assert all(set(a.get("langfuse.trace.tags", ())) == {"eval", "dev-01"} for a in attrs)
    assert any(a.get("langfuse.observation.type") == "generation" for a in attrs)
    exported = repr(attrs)
    assert OPENROUTER_KEY not in exported
    assert REDACTED in exported
    assert any(s.name == tracing.TRACE_NAME for s in spans)


def test_run_config_survives_handler_failure() -> None:
    def broken() -> Any:
        raise RuntimeError("boom")

    tracer = RunTracer(client=object(), handler_factory=broken, flush_timeout_s=1.0)
    base = {"configurable": {"thread_id": "r"}}
    assert tracer.run_config(base, "r") == base


def test_flush_errors_are_swallowed() -> None:
    class Client:
        def flush(self) -> None:
            raise ConnectionError("down")

    RunTracer(client=Client(), handler_factory=lambda: None, flush_timeout_s=1.0).flush()


def test_setup_failure_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    import langfuse

    def boom(**_k: Any) -> Any:
        raise ValueError("bad config")

    monkeypatch.setattr(langfuse, "Langfuse", boom)
    assert make_run_tracer(traced_settings()) is None


def test_unreadable_settings_mean_no_tracing() -> None:
    from types import SimpleNamespace

    assert make_run_tracer(SimpleNamespace()) is None  # type: ignore[arg-type]


def test_errors_and_serialized_objects_are_masked_at_export(no_network: None) -> None:
    """An exception text with a key passes only through the span-level mask."""
    exporter = InMemorySpanExporter()
    tracer = make_run_tracer(
        traced_settings("pk-lf-test-errors"),
        span_exporter=exporter,
        tracer_provider=TracerProvider(),
    )
    assert tracer is not None

    def node(state: _S) -> dict[str, str]:
        raise RuntimeError(f"provider said: bad key {OPENROUTER_KEY}")

    g = StateGraph(_S)
    g.add_node("n", node)
    g.add_edge(START, "n")
    g.add_edge("n", END)
    with pytest.raises(RuntimeError):
        g.compile().invoke({"x": "hi"}, tracer.run_config({}, "run-err"))
    tracer.flush()
    spans = exporter.get_finished_spans()
    assert spans
    exported = repr([dict(s.attributes or {}) for s in spans])
    assert "provider said: bad key [REDACTED]" in exported  # error text exported, masked
    assert OPENROUTER_KEY not in exported
    statuses = [s.status.description or "" for s in spans]
    assert any("provider said: bad key [REDACTED]" in d for d in statuses)
    assert not any(OPENROUTER_KEY in d for d in statuses)
    events = repr([(e.name, dict(e.attributes or {})) for s in spans for e in s.events])
    assert OPENROUTER_KEY not in events


def test_mask_span_attributes_patches_only_changed_strings() -> None:
    from types import SimpleNamespace

    spans = {
        "a": SimpleNamespace(
            attributes={"x": f"k={OPENROUTER_KEY}", "n": 3, "seq": ("ok", DEMO_PASSWORD)}
        ),
        "b": SimpleNamespace(attributes={"y": "clean"}),
    }
    patches = mask_span_attributes(spans, (OPENROUTER_KEY, DEMO_PASSWORD))
    assert set(patches) == {"a"}
    assert OPENROUTER_KEY not in patches["a"]["x"]
    assert patches["a"]["seq"] == ("ok", REDACTED)
    assert "n" not in patches["a"]


def test_flush_is_bounded() -> None:
    import threading
    import time

    release = threading.Event()

    class Slow:
        def flush(self) -> None:
            release.wait(5)

    tracer = RunTracer(client=Slow(), handler_factory=lambda: None, flush_timeout_s=0.2)
    started = time.monotonic()
    tracer.flush()
    assert time.monotonic() - started < 1.5
    release.set()
