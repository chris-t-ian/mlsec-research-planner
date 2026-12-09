"""scripts/openrouter_usage.py offline: MockTransport, key never leaks, friendly failures."""

from __future__ import annotations

import importlib.util
import logging
from types import ModuleType, SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr

from mlsec_planner.config import PROJECT_ROOT

KEY = "sk-or-v1-FAKE-KEY-0123456789abcdef"


def _load() -> ModuleType:
    path = PROJECT_ROOT / "scripts" / "openrouter_usage.py"
    spec = importlib.util.spec_from_file_location("openrouter_usage", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


script = _load()


@pytest.fixture(autouse=True)
def fake_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        script, "get_settings", lambda: SimpleNamespace(openrouter_api_key=SecretStr(KEY))
    )


def _client(handler: httpx.MockTransport) -> httpx.Client:
    return httpx.Client(transport=handler)


def _run(handler: object, sleeps: list[float] | None = None) -> int:
    transport = httpx.MockTransport(handler)  # type: ignore[arg-type]
    return script.main(
        client=_client(transport), sleep=(sleeps if sleeps is not None else []).append
    )


def _assert_no_leak(capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture) -> str:
    cap = capsys.readouterr()
    assert KEY not in cap.out and KEY not in cap.err
    assert all(KEY not in r.getMessage() for r in caplog.records)
    assert "Traceback" not in cap.err
    return cap.out + cap.err


def test_prints_usage_and_limit(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.headers["authorization"])
        body = {
            "data": {"label": "secret-label", "usage": 1.25, "limit": 5, "limit_remaining": 3.75}
        }
        return httpx.Response(200, json=body)

    with caplog.at_level(logging.DEBUG):
        assert _run(handler) == 0
    out = _assert_no_leak(capsys, caplog)
    assert seen == [f"Bearer {KEY}"]
    assert "usage: 1.25" in out and "limit: 5" in out and "limit_remaining: 3.75" in out
    assert "secret-label" not in out


def test_limit_remaining_is_optional(capsys: pytest.CaptureFixture[str]) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": {"usage": 0.5, "limit": None}})

    assert _run(handler) == 0
    out = capsys.readouterr().out
    assert "usage: 0.5" in out and "remaining" not in out


def test_401_is_friendly_and_not_retried(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(401, text=f"bad key {KEY}")

    with caplog.at_level(logging.DEBUG):
        assert _run(handler) == 1
    out = _assert_no_leak(capsys, caplog)
    assert "rejected the API key" in out and len(calls) == 1


def test_5xx_retries_with_backoff_then_fails(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[int] = []
    sleeps: list[float] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(503, text=KEY)

    with caplog.at_level(logging.DEBUG):
        assert _run(handler, sleeps) == 1
    out = _assert_no_leak(capsys, caplog)
    assert len(calls) == script.ATTEMPTS and len(sleeps) == script.ATTEMPTS - 1
    assert "not reachable" in out


def test_timeout_is_friendly(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout(f"timed out {KEY}", request=req)

    with caplog.at_level(logging.DEBUG):
        assert _run(handler) == 1
    out = _assert_no_leak(capsys, caplog)
    assert "timeout" in out


def test_recovers_after_a_5xx(capsys: pytest.CaptureFixture[str]) -> None:
    answers = iter([503, 200])

    def handler(req: httpx.Request) -> httpx.Response:
        if next(answers) == 503:
            return httpx.Response(503)
        return httpx.Response(200, json={"data": {"usage": 2, "limit": 10}})

    assert _run(handler) == 0
    assert "usage: 2" in capsys.readouterr().out


def test_missing_key_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(script, "get_settings", lambda: SimpleNamespace(openrouter_api_key=None))
    assert script.main() == 2
    assert "OPENROUTER_API_KEY" in capsys.readouterr().err
