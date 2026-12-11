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


def test_failure_cause_is_collected_redacted_and_written() -> None:
    import json

    from mlsec_planner.agent.planner import llm_client

    collector = script.FailureCollector()
    llm_client.logger.addHandler(collector)
    try:
        llm_client.logger.warning(
            "%s: LLM call failed after retries (model %s): %s: %s",
            "judge",
            "m",
            "_ParseFailure",
            "NoveltyOut key=sk-or-v1-abcdefghijklmnop12345",
        )
        llm_client.logger.info("ignored")
    finally:
        llm_client.logger.removeHandler(collector)
    assert len(collector.failures) == 1
    text = collector.failures[0]
    assert "judge: LLM call failed after retries" in text and "_ParseFailure" in text
    assert "abcdefghijklmnop" not in text
    out = json.loads(
        json.dumps(script.state_output({"status": "failed"}, collector.failures))  # type: ignore[arg-type]
    )
    assert out["failures"] == collector.failures and out["status"] == "failed"


def test_show_failures_prints(capsys: pytest.CaptureFixture[str]) -> None:
    script.show_failures([])
    assert capsys.readouterr().out == ""
    script.show_failures(["judge: LLM call failed"])
    assert "Failures" in capsys.readouterr().out


def test_default_sources_leave_out_semantic_scholar() -> None:
    args = script.build_parser().parse_args(["--idea-id", "dev-01", "--budget", "0.1"])
    assert args.sources == "local_kb,arxiv,openalex"
    assert [s.value for s in script.parse_sources(args.sources)] == [
        "local_kb", "arxiv", "openalex"]  # fmt: skip
    assert script.parse_sources("all") is None  # all four
    assert [s.value for s in script.parse_sources("local_kb,semantic_scholar")] == [
        "local_kb", "semantic_scholar"]  # fmt: skip


def test_state_output_records_a_surviving_dimension_conflict() -> None:
    import contract_factories as f

    from mlsec_planner.contracts import Verdict

    clash = f.assessment(judgement=f.novelty_out(uncovered_dimension="none"))  # partially_done
    out = script.state_output({"assessment": clash}, [])  # type: ignore[arg-type]
    assert "partially_done" in out["dimension_conflict"]
    ok = f.assessment(
        judgement=f.novelty_out(verdict=Verdict.ALREADY_DONE, uncovered_dimension="none")
    )
    assert script.state_output({"assessment": ok}, [])["dimension_conflict"] is None  # type: ignore[arg-type]
    assert script.state_output({}, [])["dimension_conflict"] is None  # type: ignore[arg-type]
