"""app/main.py is planner-only: messages reach handle_idea after the rate limit (offline)."""

from __future__ import annotations

import importlib
import re
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, ClassVar

import pytest

from mlsec_planner import startup

APP_DIR = Path(__file__).resolve().parents[2] / "app"
REMOVED = ("mlsec_planner.agent.graph", "mlsec_planner.agent.state")
REMOVED_PREFIXES = (*REMOVED, "mlsec_planner.rag_trace", "mlsec_planner.generation.answer")


@pytest.fixture
def main_module(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(startup, "run_checks", lambda target="app", settings=None: [])
    monkeypatch.delitem(sys.modules, "main", raising=False)
    module: ModuleType = importlib.import_module("main")
    yield module
    sys.modules.pop("main", None)


class FakeMessage:
    sent: ClassVar[list[str]] = []

    def __init__(self, content: str = "", **_k: Any) -> None:
        self.content = content

    async def send(self) -> None:
        FakeMessage.sent.append(self.content)


def patch_session(monkeypatch: pytest.MonkeyPatch, main: Any, allowed: bool) -> list[str]:
    FakeMessage.sent = []
    handled: list[str] = []

    async def fake_handle_idea(idea: str) -> None:
        handled.append(idea)

    limiter = SimpleNamespace(
        check=lambda sid: SimpleNamespace(allowed=allowed, message="slow down")
    )
    monkeypatch.setattr(main, "handle_idea", fake_handle_idea)
    monkeypatch.setattr(main, "default_rate_limiter", lambda: limiter)
    monkeypatch.setattr(main.cl, "Message", FakeMessage)
    monkeypatch.setattr(main.cl, "context", SimpleNamespace(session=SimpleNamespace(id="s1")))
    return handled


async def test_message_reaches_planner_handler(
    main_module: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    handled = patch_session(monkeypatch, main_module, allowed=True)
    await main_module.on_message(SimpleNamespace(content="idea about MIA"))
    assert handled == ["idea about MIA"]


async def test_rate_limited_message_does_not_reach_planner(
    main_module: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    handled = patch_session(monkeypatch, main_module, allowed=False)
    await main_module.on_message(SimpleNamespace(content="idea"))
    assert handled == [] and FakeMessage.sent == ["slow down"]


def test_app_imports_no_legacy_modules() -> None:
    import ast

    offenders: list[str] = []
    for path in sorted(APP_DIR.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            offenders += [
                f"{path.name}: {n}"
                for n in names
                if any(n == p or n.startswith(p + ".") for p in REMOVED_PREFIXES)
            ]
    assert not offenders, offenders
    assert not (APP_DIR / "render.py").exists()
    assert re.search(r"planner", (APP_DIR / "main.py").read_text())


async def test_developer_switch_is_off_by_default_and_follows_the_setting(
    main_module: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import planner_chat

    store: dict[str, Any] = {}
    monkeypatch.setattr(planner_chat.cl.user_session, "set", lambda k, v: store.__setitem__(k, v))
    monkeypatch.setattr(planner_chat.cl.user_session, "get", lambda k, d=None: store.get(k, d))
    assert planner_chat.developer_view() is False
    await main_module.on_settings_update({"developer_view": True})
    assert planner_chat.developer_view() is True
    await main_module.on_settings_update({"developer_view": False})
    assert planner_chat.developer_view() is False
    await main_module.on_settings_update({"developer_view": "yes"})  # only a real True counts
    assert planner_chat.developer_view() is False


def test_developer_view_without_a_session_is_the_user_view() -> None:
    import planner_chat

    assert planner_chat.developer_view() is False
