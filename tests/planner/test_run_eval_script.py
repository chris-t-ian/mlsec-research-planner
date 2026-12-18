"""scripts/run_eval.py, offline: fake graph runner and wiring, no network, no paid call.
Only synthetic benchmark files; never the real test set."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import contract_factories as f
import pytest
import yaml
from pydantic import SecretStr

from mlsec_planner.benchmark.novelty import BenchmarkItem
from mlsec_planner.config import PROJECT_ROOT, Settings
from mlsec_planner.contracts import RunStatus, Verdict


def _load() -> ModuleType:
    path = PROJECT_ROOT / "scripts" / "run_eval.py"
    spec = importlib.util.spec_from_file_location("run_eval", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["run_eval"] = mod
    spec.loader.exec_module(mod)
    return mod


script = _load()
SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]
LABEL_WHY = "SECRET-WHY-TEXT-xyzzy"
LABEL_NOTES = "SECRET-NOTES-TEXT-plugh"


def item(item_id: str = "dev-01", **over: Any) -> BenchmarkItem:
    data: dict[str, Any] = {
        "id": item_id,
        "idea": f"Idea text of {item_id}: a local likelihood-ratio attack on TVAE data?",
        "notes": LABEL_NOTES,
        "expected_verdict": Verdict.PARTIALLY_DONE,
        "acceptable_verdicts": [Verdict.PARTIALLY_DONE],
        "expected_ids": [f.PAPER_A],
        "neighbor_ids": [],
        "expected_topic": "membership_inference",
        "why": LABEL_WHY,
    }
    return BenchmarkItem(**(data | over))


def state(usd: float = 0.01, **over: Any) -> Any:
    return f.planner_state(
        llm_calls=[f.llm_call(node="literature_worker", usd=usd), f.llm_call(node="judge", usd=0)],
        report=f.research_report(status=RunStatus.COMPLETED),
        **over,
    )


class Fakes:
    def __init__(self, runner: Any = None) -> None:
        self.runner = runner or (lambda s: state())
        self.states: list[Any] = []
        self.gates: list[tuple[Any, Any]] = []
        self.paths: list[Path] = []

    def wiring(self, settings: Settings, path: Path) -> Any:
        self.paths.append(path)
        return object()

    def graph(self, wiring: Any, st: Any, run_id: str, g1: Any, g2: Any = None) -> Any:
        self.states.append(st)
        self.gates.append((g1, g2))
        return self.runner(st)


def run(tmp_path: Path, items: list[BenchmarkItem], fakes: Fakes | None = None, **kw: Any) -> Any:
    fakes = fakes or Fakes()
    recs = script.run_eval(
        SETTINGS,
        items,
        repeats=kw.get("repeats", 1),
        budget_per_run=kw.get("budget", 0.1),
        max_total=kw.get("max_total", 10.0),
        out=tmp_path / "out",
        wiring_factory=fakes.wiring,
        graph_runner=fakes.graph,
        stamp="t",
        n_resamples=200,
    )
    return recs, fakes


def test_record_from_a_fake_run(tmp_path: Path) -> None:
    recs, fakes = run(tmp_path, [item()])
    r = recs[0]
    assert (r.item_id, r.repeat, r.outcome, r.status) == ("dev-01", 1, "ok", "completed")
    assert r.verdict == "partially_done" and r.acceptable
    assert r.uncovered_dimension is not None and r.dimension_conflict is None
    assert r.expected_in_literature == [f.PAPER_A] and r.expected_in_context == [f.PAPER_A]
    assert r.expected_cited == [f.PAPER_A] and r.quotes_verified == 1 and r.quotes_failed == 0
    assert r.design_reached and r.template == "mia_gen_lra" and r.config_valid
    assert r.gate2_reached and r.critic_checks["seeds"] == "warning"
    assert r.overclaim_status == "disabled" and r.overclaim_findings == 0
    assert r.cost_usd == pytest.approx(0.01) and set(r.per_node) == {"literature_worker", "judge"}
    assert fakes.gates == [("approve", "approve")]
    on_disk = json.loads((tmp_path / "out" / "dev-01__r1.json").read_text())
    assert on_disk["item_id"] == "dev-01"
    assert (tmp_path / "out" / "summary.md").exists() and (
        tmp_path / "out" / "summary.json"
    ).exists()
    assert fakes.paths[0].name == "eval-dev-01-r1-t.checkpoints.sqlite"


def test_accuracy_uses_acceptable_verdicts(tmp_path: Path) -> None:
    both = item("dev-01", acceptable_verdicts=[Verdict.PARTIALLY_DONE, Verdict.ALREADY_DONE])
    narrow = item("dev-02", acceptable_verdicts=[Verdict.ALREADY_DONE])  # the fake says partial
    recs, _ = run(tmp_path, [both, narrow])
    assert [r.acceptable for r in recs] == [True, False]
    summary = script.summarize(recs, n_resamples=100)
    assert summary["overall"]["verdict_accuracy"]["estimate"] == pytest.approx(0.5)
    assert summary["per_item"]["dev-02"]["verdict_accuracy"]["mean"] == 0.0


def failed_judge_state() -> Any:
    return f.planner_state(
        assessment=None,
        design=None,
        critic=None,
        gate2=None,
        llm_calls=[f.llm_call(node="judge", usd=0.002)],
        report=f.research_report(status=RunStatus.FAILED),
    )


def test_judge_failure_is_listed_and_left_out_of_accuracy(tmp_path: Path) -> None:
    results = iter([state(), failed_judge_state()])
    recs, _ = run(tmp_path, [item(), item("dev-02")], Fakes(lambda s: next(results)))
    assert [r.judge_failed for r in recs] == [False, True]
    assert not recs[1].design_reached and recs[1].verdict is None
    summary = script.summarize(recs, n_resamples=100)
    acc = summary["overall"]["verdict_accuracy"]
    assert (acc["n_items"], acc["n_runs"], acc["estimate"]) == (1, 1, 1.0)
    assert summary["judge_failures"] == [{"item": "dev-02", "repeat": 1}]
    assert "Judge failures" in (tmp_path / "out" / "summary.md").read_text()


def test_failed_run_is_recorded_charged_and_counted_wrong(tmp_path: Path) -> None:
    def runner(st: Any) -> Any:
        raise RuntimeError("sk-secret boom")

    recs, _ = run(tmp_path, [item()], Fakes(runner), max_total=1.0)
    assert (recs[0].outcome, recs[0].error) == ("failed", "RuntimeError")
    data = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert data["spent_usd"] == pytest.approx(0.1)
    assert "sk-secret" not in (tmp_path / "out" / "summary.md").read_text()
    assert script.summarize(recs, n_resamples=50)["overall"]["verdict_accuracy"]["estimate"] == 0.0


def test_order_is_idea_major(tmp_path: Path) -> None:
    recs, fakes = run(tmp_path, [item("dev-01"), item("dev-02")], repeats=2)
    assert [(r.item_id, r.repeat) for r in recs] == [
        ("dev-01", 1), ("dev-01", 2), ("dev-02", 1), ("dev-02", 2)]  # fmt: skip
    ideas = [s["idea"] for s in fakes.states]
    assert ideas[0] == ideas[1] != ideas[2] == ideas[3]


def test_cap_stops_before_a_run_that_would_exceed_it(tmp_path: Path) -> None:
    recs, fakes = run(tmp_path, [item(), item("dev-02")], repeats=2, budget=0.1, max_total=0.25)
    assert len(fakes.states) == 4 and all(r.outcome == "ok" for r in recs)
    expensive = Fakes(lambda s: state(usd=0.2))
    recs, fakes = run(
        tmp_path / "b", [item(), item("dev-02")], expensive, budget=0.1, max_total=0.25
    )
    assert [r.outcome for r in recs] == ["ok", "skipped"]
    assert len(fakes.states) == 1
    assert recs[1].error == "max-total reached"
    data = json.loads((tmp_path / "b" / "out" / "summary.json").read_text())
    assert data["stop_reason"] == "cap" and data["skipped_runs"] == 1


def test_agent_input_contains_no_label(tmp_path: Path) -> None:
    it = item(expected_ids=["arxiv:2508.21146"], neighbor_ids=["arxiv:1702.07476"])
    _, fakes = run(tmp_path, [it])
    seen = fakes.states[0]
    assert seen["idea"] == it.idea
    blob = json.dumps(dict(seen), default=str)
    for secret in (
        LABEL_WHY,
        LABEL_NOTES,
        "arxiv:2508.21146",
        "arxiv:1702.07476",
        "partially_done",
    ):
        assert secret not in blob


def test_overall_ci_needs_two_items_and_prints_n(tmp_path: Path) -> None:
    run(tmp_path / "one", [item()], repeats=3)
    md_one = (tmp_path / "one" / "out" / "summary.md").read_text()
    assert "no CI" in md_one and "1 items, 3 runs" in md_one
    run(tmp_path / "many", [item("dev-01"), item("dev-02"), item("dev-03")], repeats=2)
    md = (tmp_path / "many" / "out" / "summary.md").read_text()
    assert "3 items, 6 runs" in md and "[" in md and "design reached" in md


def test_summarize_only_rebuilds_from_records_without_any_call(tmp_path: Path) -> None:
    recs, _ = run(tmp_path, [item(), item("dev-02")])
    out = tmp_path / "out"
    before = json.loads((out / "summary.json").read_text())
    (out / "summary.md").unlink()
    (out / "summary.json").unlink()
    rebuilt = script.summarize_only(out, n_resamples=200)
    assert [(r.item_id, r.cost_usd) for r in rebuilt] == [(r.item_id, r.cost_usd) for r in recs]
    after = json.loads((out / "summary.json").read_text())
    assert after["overall"] == before["overall"] and after["spent_usd"] == pytest.approx(0.02)
    assert (out / "summary.md").exists()
    with pytest.raises(script.EvalSetupError):
        script.summarize_only(tmp_path / "empty_dir_does_not_exist")


# ------------------------------------------------------------------ CLI


def write_benchmark(path: Path, *items: BenchmarkItem) -> Path:
    path.write_text(yaml.safe_dump([i.model_dump(mode="json") for i in items]), encoding="utf-8")
    return path


def cli(monkeypatch: pytest.MonkeyPatch, *argv: str) -> int:
    monkeypatch.setattr(script, "get_settings", lambda: SETTINGS)
    monkeypatch.setattr(script, "configure_logging", lambda level: None)

    def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("must not build clients, load the e2e script or run the graph")

    monkeypatch.setattr(script, "default_wiring_factory", boom)
    monkeypatch.setattr(script, "run_eval", boom)
    monkeypatch.setattr(script.bakeoff, "_load_e2e", boom)
    return int(script.main(list(argv)))


def test_dry_run_prints_the_plan_and_makes_no_call(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    bench = write_benchmark(tmp_path / "dev_fixture.yaml", item("dev-01"), item("dev-02"))
    rc = cli(
        monkeypatch, "--benchmark", str(bench), "--repeats", "3", "--budget-per-run", "0.15",
        "--max-total", "2.00", "--dry-run", "--out", str(tmp_path / "o"),
    )  # fmt: skip
    out = capsys.readouterr().out
    assert rc == 0 and "planned runs: 6" in out and "$0.90" in out
    assert "idea-major" in out and "local_kb, arxiv, openalex" in out
    assert not (tmp_path / "o").exists()


def test_dry_run_warns_when_the_cap_is_too_small(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    bench = write_benchmark(tmp_path / "dev_fixture.yaml", item("dev-01"), item("dev-02"))
    cli(
        monkeypatch, "--benchmark", str(bench), "--repeats", "3", "--budget-per-run", "0.15",
        "--max-total", "0.50", "--dry-run",
    )  # fmt: skip
    out = capsys.readouterr().out
    assert "warning:" in out and "3 of 6" in out


def test_test_set_guard_refuses_without_the_flag_and_never_opens_the_file(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    bench = write_benchmark(tmp_path / "test_fixture.yaml", item())

    def no_open(*a: Any, **k: Any) -> Any:
        raise AssertionError("the guarded file must not be loaded")

    monkeypatch.setattr(script, "load_benchmark", no_open)
    rc = cli(
        monkeypatch, "--benchmark", str(bench), "--budget-per-run", "0.1", "--max-total", "1",
        "--dry-run",
    )  # fmt: skip
    cap = capsys.readouterr()
    assert rc == 2 and cap.out.strip() == "test set: run by Chris with --allow-test-set"
    assert "dev-01" not in cap.out + cap.err


def test_test_set_guard_allows_the_flag(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    bench = write_benchmark(tmp_path / "test_fixture.yaml", item())
    rc = cli(
        monkeypatch, "--benchmark", str(bench), "--budget-per-run", "0.1", "--max-total", "1",
        "--dry-run", "--allow-test-set",
    )  # fmt: skip
    assert rc == 0 and "planned runs: 1" in capsys.readouterr().out


def test_unknown_item_and_bad_budget_are_friendly_failures(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    bench = write_benchmark(tmp_path / "dev_fixture.yaml", item())
    assert cli(
        monkeypatch, "--benchmark", str(bench), "--ideas", "dev-77", "--budget-per-run", "0.1",
        "--max-total", "1", "--dry-run",
    ) == 2  # fmt: skip
    assert "dev-77" in capsys.readouterr().err
    assert cli(
        monkeypatch, "--benchmark", str(bench), "--budget-per-run", "99", "--max-total", "1",
        "--dry-run",
    ) == 2  # fmt: skip
    assert "budget-per-run" in capsys.readouterr().err


def test_summarize_only_cli(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    run(tmp_path, [item(), item("dev-02")])
    rc = cli(monkeypatch, "--summarize-only", str(tmp_path / "out"), "--resamples", "50")
    assert rc == 0 and "Eval summary" in capsys.readouterr().out


def test_out_inside_benchmarks_is_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    bench = write_benchmark(tmp_path / "dev_fixture.yaml", item())
    rc = cli(
        monkeypatch, "--benchmark", str(bench), "--budget-per-run", "0.1", "--max-total", "1",
        "--dry-run", "--out", str(PROJECT_ROOT / "benchmarks" / "x"),
    )  # fmt: skip
    assert rc == 2 and "benchmarks" in capsys.readouterr().err


def test_record_mode_commits_only_completed_runs(tmp_path: Path) -> None:
    """Record mode: a COMPLETED run reaches the (tmp) shared store, a FAILED one does not."""
    from langchain_core.messages import AIMessage

    from mlsec_planner.llm_replay import STORE_FILE, ReplayStore

    cache = tmp_path / "cache"
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        openrouter_api_key=SecretStr("test-key"),
        llm={"replay_mode": "record"},
        paths={"cache_dir": cache},
    )
    store_path = cache / STORE_FILE

    def go(status: RunStatus, key: str) -> None:
        staged_seen: list[Any] = []

        def wiring(s: Settings, path: Path, replay_store: Any = None) -> Any:
            staged_seen.append(replay_store)
            return object()

        def graph(w: Any, st: Any, run_id: str, g1: Any, g2: Any = None) -> Any:
            staged_seen[0].put(key, "m", "main", AIMessage(content="x"))
            return f.planner_state(
                llm_calls=[f.llm_call(node="judge", usd=0)],
                report=f.research_report(status=status),
            )

        script.run_one(settings, item(), 0.1, tmp_path / "o", wiring, graph, "t", 1)

    go(RunStatus.FAILED, "k-failed")
    assert not store_path.exists()
    go(RunStatus.COMPLETED, "k-ok")
    assert ReplayStore(store_path).get("k-ok") is not None
    assert ReplayStore(store_path).get("k-failed") is None


@pytest.mark.parametrize("exc", [sqlite3.OperationalError("disk I/O error"), OSError("no space")])
def test_commit_error_keeps_record_and_is_friendly(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    exc: Exception,
) -> None:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        openrouter_api_key=SecretStr("test-key"),
        llm={"replay_mode": "record"},
        paths={"cache_dir": tmp_path / "cache"},
    )

    def boom(*a: Any, **k: Any) -> Any:
        raise exc

    monkeypatch.setattr(script, "commit_staged", boom)

    def graph(w: Any, st: Any, run_id: str, g1: Any, g2: Any = None) -> Any:
        return f.planner_state(
            llm_calls=[f.llm_call(node="judge", usd=0)],
            report=f.research_report(status=RunStatus.COMPLETED),
        )

    rec = script.run_one(
        settings,
        item(),
        0.1,
        tmp_path / "o",
        lambda s, p, replay_store=None: object(),
        graph,
        "t",
        1,
    )
    assert rec.status == RunStatus.COMPLETED.value
    cap = capsys.readouterr()
    assert "could not be saved" in cap.out
    assert str(exc) not in cap.out + cap.err
    assert "Traceback" not in cap.out + cap.err


@pytest.mark.parametrize("name", ["Test.yaml", "TEST_set.yaml", "test.yaml"])
def test_is_test_set_ignores_case(name: str) -> None:
    assert script.is_test_set(Path(name))
    assert not script.is_test_set(Path("dev.yaml"))
