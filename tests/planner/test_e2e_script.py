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


# ------------------------------------------------------------------ record on success

import sqlite3  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from langchain_core.messages import AIMessage  # noqa: E402
from pydantic import SecretStr  # noqa: E402

from mlsec_planner.config import Settings  # noqa: E402
from mlsec_planner.contracts import RunStatus  # noqa: E402
from mlsec_planner.llm_replay import STORE_FILE, ReplayStore, ReplayStoreError  # noqa: E402


def _record_main(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, graph: Any) -> tuple[Path, Path]:
    cache, out = tmp_path / "cache", tmp_path / "out"
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        openrouter_api_key=SecretStr("k"),
        llm={"replay_mode": "record"},
        paths={"cache_dir": cache},
    )
    monkeypatch.setattr(script, "get_settings", lambda: settings)
    monkeypatch.setattr(script, "configure_logging", lambda level: None)
    monkeypatch.setattr(script, "OUT_DIR", out)
    monkeypatch.setattr(script, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(script, "load_benchmark", lambda p: [SimpleNamespace(id="dev-x")])
    monkeypatch.setattr(script, "agent_input", lambda item: "an idea")

    def wiring(s: Any, path: Path, sources: Any = None, replay_store: Any = None) -> Any:
        replay_store.put("k1", "m", "main", AIMessage(content="answer"))
        return FakeWiring()

    monkeypatch.setattr(script, "build_wiring", wiring)
    monkeypatch.setattr(script, "run_graph", graph)
    monkeypatch.setattr(
        sys, "argv", ["run_planner_e2e.py", "--idea-id", "dev-x", "--budget", "0.1"]
    )
    return cache / STORE_FILE, out


def _completed(*a: Any, **k: Any) -> Any:
    return f.planner_state(report=f.research_report(status=RunStatus.COMPLETED))


def _raise(exc: BaseException) -> Any:
    def go(*a: Any, **k: Any) -> Any:
        raise exc

    return go


@pytest.mark.parametrize("exc, code", [(RuntimeError("boom"), 1), (KeyboardInterrupt(), 130)])
def test_failed_or_interrupted_run_commits_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, exc: BaseException, code: int
) -> None:
    store, _ = _record_main(monkeypatch, tmp_path, _raise(exc))
    assert script.main() == code  # the run started and failed (not a setup error)
    assert not store.exists()


def test_completed_run_commits_after_outputs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store, out = _record_main(monkeypatch, tmp_path, _completed)
    seen: list[bool] = []
    real = script.commit_staged

    def spy(staged: Any, *, completed: bool) -> int:
        seen.append(any(out.glob("*.json")) and any(out.glob("*.md")))
        return real(staged, completed=completed)

    monkeypatch.setattr(script, "commit_staged", spy)
    assert script.main() == 0
    assert seen == [True]
    assert ReplayStore(store).get("k1") is not None


@pytest.mark.parametrize(
    "exc",
    [ReplayStoreError("locked"), sqlite3.OperationalError("disk I/O error"), OSError("no space")],
)
def test_commit_error_keeps_outputs_and_is_friendly(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    exc: Exception,
) -> None:
    store, out = _record_main(monkeypatch, tmp_path, _completed)
    monkeypatch.setattr(script, "commit_staged", _raise(exc))
    assert script.main() == 0
    captured = capsys.readouterr()
    assert any(out.glob("*.json")) and any(out.glob("*.md"))
    assert "could not be saved" in captured.out
    assert str(exc) not in captured.out + captured.err
    assert "Traceback" not in captured.out + captured.err
    assert not store.exists()
