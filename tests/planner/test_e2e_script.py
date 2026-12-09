"""scripts/run_planner_e2e.py wiring, offline: the infra is closed on success and on failure."""

from __future__ import annotations

import importlib.util
from types import ModuleType
from typing import Any

import contract_factories as f
import pytest

from mlsec_planner.config import PROJECT_ROOT


def _load() -> ModuleType:
    path = PROJECT_ROOT / "scripts" / "run_planner_e2e.py"
    spec = importlib.util.spec_from_file_location("run_planner_e2e", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


script = _load()


class FakeWiring:
    deps = object()

    def __init__(self) -> None:
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


class FakeGraph:
    def __init__(self, error: Exception | None) -> None:
        self.error = error

    def invoke(self, state: Any, config: Any) -> dict[str, Any]:
        if self.error:
            raise self.error
        return {"ok": True}


def test_infra_closed_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(script, "build_graph", lambda deps: FakeGraph(None))
    w = FakeWiring()
    assert script.run_graph(w, f.planner_state(), "r", "approve") == {"ok": True}
    assert w.closed == 1


def test_infra_closed_on_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(script, "build_graph", lambda deps: FakeGraph(RuntimeError("boom")))
    w = FakeWiring()
    with pytest.raises(RuntimeError):
        script.run_graph(w, f.planner_state(), "r", "approve")
    assert w.closed == 1
