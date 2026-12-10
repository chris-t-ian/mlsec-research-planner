"""scripts/run_bakeoff.py, offline: fake graph runner, fake sources, no network, no paid call."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import contract_factories as f
import planner_fakes as pf
import pytest
from langchain_core.messages import AIMessage
from pydantic import SecretStr

from mlsec_planner.agent.planner.wiring import ALL_SOURCES, build_graph_deps
from mlsec_planner.benchmark.novelty import BenchmarkItem
from mlsec_planner.config import PROJECT_ROOT, ModelPrice, Settings
from mlsec_planner.contracts import RunStatus, Source, Verdict
from mlsec_planner.events import NullSink


def _load() -> ModuleType:
    path = PROJECT_ROOT / "scripts" / "run_bakeoff.py"
    spec = importlib.util.spec_from_file_location("run_bakeoff", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["run_bakeoff"] = mod  # pydantic resolves annotations through sys.modules
    spec.loader.exec_module(mod)
    return mod


script = _load()

CANDIDATE = "cand/worker-20260101"
OTHER = "cand/other-20260101"
_BASE = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]
_PRICE = ModelPrice(usd_per_1m_in=1.0, usd_per_1m_out=2.0)
SETTINGS = _BASE.model_copy(
    update={
        "models": _BASE.models.model_copy(
            update={"prices": {**_BASE.models.prices, CANDIDATE: _PRICE, OTHER: _PRICE}}
        )
    }
)


def item(**over: Any) -> BenchmarkItem:
    data: dict[str, Any] = {
        "id": "dev-01",
        "idea": "Does a local likelihood-ratio attack beat DCR on TVAE synthetic data?",
        "expected_verdict": Verdict.PARTIALLY_DONE,
        "acceptable_verdicts": [Verdict.PARTIALLY_DONE],
        "expected_ids": [f.PAPER_A],
        "neighbor_ids": [],
        "expected_topic": "membership_inference",
        "why": "test",
    }
    return BenchmarkItem.model_validate(data | over)


# ------------------------------------------------------------------ scoring


def test_score_verdict_ok_and_expected_quote_verified() -> None:
    s = script.score_assessment(item(), f.assessment())
    assert s.verdict_ok and s.expected_found == [f.PAPER_A] and s.scored
    assert (s.quotes_verified, s.quotes_failed) == (1, 0)


def test_score_wrong_verdict_is_not_scored() -> None:
    a = f.assessment(judgement=f.novelty_out(verdict=Verdict.ALREADY_DONE))
    s = script.score_assessment(item(), a)
    assert not s.verdict_ok and not s.scored and s.expected_found == [f.PAPER_A]


def test_score_verdict_right_but_expected_id_not_cited() -> None:
    a = f.assessment(
        judgement=f.novelty_out(closest_work=[f.closest_work_data(paper_id="local:other")])
    )
    s = script.score_assessment(item(), a)
    assert s.verdict_ok and s.expected_found == [] and not s.scored


def test_score_expected_id_cited_with_failed_quote_is_not_scored() -> None:
    a = f.assessment(failed_quotes=[f.quote()])
    s = script.score_assessment(item(), a)
    assert s.verdict_ok and s.expected_found == [] and not s.scored
    assert (s.quotes_verified, s.quotes_failed) == (0, 1)


def test_score_no_prior_work_item_needs_only_the_verdict() -> None:
    it = item(
        expected_verdict=Verdict.NO_PRIOR_WORK_FOUND,
        acceptable_verdicts=[Verdict.NO_PRIOR_WORK_FOUND],
        expected_ids=[],
    )
    a = f.assessment(judgement=f.novelty_out(verdict=Verdict.NO_PRIOR_WORK_FOUND, closest_work=[]))
    assert script.score_assessment(it, a).scored


def test_score_without_assessment() -> None:
    s = script.score_assessment(item(), None)
    assert s.verdict is None and not s.scored


# ------------------------------------------------------------------ setup refusals


def test_unknown_model_or_missing_price_is_refused() -> None:
    with pytest.raises(script.BakeoffSetupError, match="no entry"):
        script.check_models(SETTINGS, [CANDIDATE, "nobody/unpriced-model"])
    with pytest.raises(script.BakeoffSetupError):
        script.check_models(SETTINGS, [" ", ""])
    assert script.check_models(SETTINGS, [CANDIDATE, CANDIDATE]) == [CANDIDATE]
    assert "nobody/unpriced-model" not in SETTINGS.models.prices  # nothing was added


def test_budget_precheck_refuses() -> None:
    script.check_budget(SETTINGS, 2, 3, 0.1, 0.6)  # exactly fits
    with pytest.raises(script.BakeoffSetupError, match="exceeds --max-total"):
        script.check_budget(SETTINGS, 2, 3, 0.1, 0.5)
    with pytest.raises(script.BakeoffSetupError):
        script.check_budget(SETTINGS, 1, 1, 5.0, 100.0)  # above planner.run_budget_usd


def test_out_dir_inside_benchmarks_is_refused() -> None:
    with pytest.raises(script.BakeoffSetupError):
        script.check_out_dir(PROJECT_ROOT / "benchmarks" / "novelty" / "x")
    script.check_out_dir(PROJECT_ROOT / "runs" / "bakeoff" / "x")


# ------------------------------------------------------------------ model override


class SpyInfra:
    def __init__(self) -> None:
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


def _wiring(settings: Settings, model: str, tmp_path: Path, infra: SpyInfra) -> Any:
    return build_graph_deps(
        settings,
        NullSink(),
        tmp_path / "ck.sqlite",
        None,
        worker_model=model,
        infra_factory=lambda s: infra,  # type: ignore[arg-type,return-value]
        clients_factory=lambda i, r, s: {s: pf.FakeSource(s, lambda q: None) for s in ALL_SOURCES},  # type: ignore[arg-type,return-value]
    )


def test_model_override_affects_only_workers(tmp_path: Path) -> None:
    infra = SpyInfra()
    cfg = script.run_settings(SETTINGS)
    w = _wiring(cfg, CANDIDATE, tmp_path, infra)
    d = w.deps
    assert d.literature_worker.llm.model == CANDIDATE
    assert d.budget_guard.worker_llm.model == CANDIDATE
    assert d.planner.llm.model == SETTINGS.models.main
    assert d.judge.llm.model == SETTINGS.models.judge
    assert d.critic.llm.model == SETTINGS.models.judge
    # price of the candidate, not of main
    assert d.literature_worker.llm.price == _PRICE
    w.close()
    assert infra.closed == 1


def test_no_override_keeps_main_for_workers(tmp_path: Path) -> None:
    w = build_graph_deps(
        SETTINGS,
        NullSink(),
        tmp_path / "ck.sqlite",
        None,
        infra_factory=lambda s: SpyInfra(),  # type: ignore[arg-type,return-value]
        clients_factory=lambda i, r, s: {s: pf.FakeSource(s, lambda q: None) for s in ALL_SOURCES},  # type: ignore[arg-type,return-value]
    )
    assert w.deps.literature_worker.llm.model == SETTINGS.models.main
    w.close()


def test_fallback_forced_off_in_a_copy_only() -> None:
    forced = script.run_settings(
        SETTINGS.model_copy(
            update={"planner": SETTINGS.planner.model_copy(update={"use_fallback_model": True})}
        )
    )
    assert forced.planner.use_fallback_model is False
    assert forced.models == SETTINGS.models  # models untouched, only the flag


def test_run_settings_does_not_mutate_the_original() -> None:
    on = SETTINGS.model_copy(
        update={"planner": SETTINGS.planner.model_copy(update={"use_fallback_model": True})}
    )
    script.run_settings(on)
    assert on.planner.use_fallback_model is True


# ------------------------------------------------------------------ schema counter


class _Inner:
    def __init__(self, answers: list[AIMessage]) -> None:
        self.answers = answers

    def invoke_messages(self, messages: Any, *, hooks: Any = None) -> AIMessage:
        return self.answers.pop(0)


def test_schema_counter_counts_invalid_arguments_and_unknown_tools() -> None:
    counter = script.SchemaCounter()
    good = {"query": "membership inference tabular"}
    msg = AIMessage(
        content="",
        tool_calls=[
            {"name": "search_local_kb", "args": good, "id": "1"},
            {"name": "search_local_kb", "args": {"nope": 1}, "id": "2"},
            {"name": "search_mars", "args": good, "id": "3"},
        ],
    )
    llm = script._CountingToolLLM(_Inner([msg]), {"search_local_kb"}, counter)
    assert llm.invoke_messages([]) is msg
    assert counter.failures == 2


# ------------------------------------------------------------------ the loop


def _factory(log: list[str]) -> Any:
    def make(settings: Settings, model: str, path: Path) -> tuple[Any, Any]:
        assert settings.planner.use_fallback_model is False
        log.append(model)
        return object(), script.SchemaCounter()

    return make


def _state(usd: float = 0.01, **over: Any) -> Any:
    return f.planner_state(
        llm_calls=[f.llm_call(node="literature_worker", usd=usd), f.llm_call(node="judge", usd=0)],
        report=f.research_report(status=RunStatus.COMPLETED),
        **over,
    )


def _bakeoff(tmp_path: Path, runner: Any, models: list[str], items: list[BenchmarkItem], **kw: Any):
    log: list[str] = []
    recs = script.run_bakeoff(
        SETTINGS,
        models,
        items,
        budget_per_run=kw.get("budget", 0.1),
        max_total=kw.get("max_total", 10.0),
        out=tmp_path / "out",
        wiring_factory=_factory(log),
        graph_runner=runner,
        stamp="t",
    )
    return recs, log


def test_loop_records_every_run_and_writes_summaries(tmp_path: Path) -> None:
    runner = lambda w, s, run_id, gate: _state()  # noqa: E731
    items = [item(), item(id="dev-02")]
    recs, log = _bakeoff(tmp_path, runner, [CANDIDATE, OTHER], items)
    assert log == [CANDIDATE, CANDIDATE, OTHER, OTHER]
    assert [r.outcome for r in recs] == ["ok"] * 4
    r = recs[0]
    assert r.scored and r.cost_usd == pytest.approx(0.01) and r.status == "completed"
    assert set(r.per_node) == {"literature_worker", "judge"}
    out = tmp_path / "out"
    assert (out / f"{CANDIDATE.replace('/', '_')}__dev-01.json").exists()
    data = json.loads((out / "summary.json").read_text())
    assert len(data["runs"]) == 4 and len(data["models"]) == 2
    md = (out / "summary.md").read_text()
    assert CANDIDATE in md and "2/2" in md and "mean cost" in md


def test_failing_run_is_recorded_and_loop_continues(tmp_path: Path) -> None:
    calls = {"n": 0}

    def runner(w: Any, s: Any, run_id: str, gate: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("sk-secret boom")
        return _state()

    recs, _ = _bakeoff(tmp_path, runner, [CANDIDATE], [item(), item(id="dev-02")])
    assert [r.outcome for r in recs] == ["failed", "ok"]
    assert recs[0].error == "RuntimeError"  # class name only, never the message
    md = (tmp_path / "out" / "summary.md").read_text()
    assert "1 failed" in md and "sk-secret" not in md


def test_worker_candidate_with_critic_provider_is_skipped_once_without_a_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = lambda w, s, run_id, gate: _state()  # noqa: E731
    clash = SETTINGS.models.critic.split("/", 1)[0].upper() + "/some-worker"  # case-insensitive
    items = [item(), item(id="dev-02")]
    recs, log = _bakeoff(tmp_path, runner, [clash, OTHER], items)
    assert log == [OTHER, OTHER]  # the clashing candidate never reached the wiring
    assert [r.outcome for r in recs] == ["skipped", "skipped", "ok", "ok"]
    assert recs[0].error == "skipped: same provider as critic"
    out = capsys.readouterr().out
    assert out.count("same provider as critic") == 1  # reported once, not per idea


def test_cumulative_cost_stops_the_run(tmp_path: Path) -> None:
    # each run really costs 0.09 of its 0.1 budget; max_total 0.25 -> second run ok (0.09+0.1
    # <= 0.25), third would exceed (0.18+0.1 > 0.25)
    runner = lambda w, s, run_id, gate: _state(usd=0.09)  # noqa: E731
    items = [item(id=f"dev-0{i}") for i in range(1, 5)]
    recs, log = _bakeoff(tmp_path, runner, [CANDIDATE], items, max_total=0.25)
    assert [r.outcome for r in recs] == ["ok", "ok", "skipped", "skipped"]
    assert len(log) == 2
    assert "skipped" not in (tmp_path / "out" / "summary.md").read_text()  # not counted as runs


def test_failed_run_is_charged_its_budget(tmp_path: Path) -> None:
    def runner(w: Any, s: Any, run_id: str, gate: Any) -> Any:
        raise RuntimeError("x")

    recs, _ = _bakeoff(
        tmp_path, runner, [CANDIDATE], [item(), item(id="dev-02")], budget=0.1, max_total=0.15
    )
    assert [r.outcome for r in recs] == ["failed", "skipped"]


def test_auto_approves_gate1(tmp_path: Path) -> None:
    seen: list[Any] = []

    def runner(w: Any, s: Any, run_id: str, gate: Any) -> Any:
        seen.append((run_id, gate, s["budget_usd"], s["idea"]))
        return _state()

    _bakeoff(tmp_path, runner, [CANDIDATE], [item()])
    assert seen[0][1] == "approve" and seen[0][2] == 0.1
    assert seen[0][0] == "bakeoff-cand_worker-20260101-dev-01-t"
    assert seen[0][3] == item().idea


def test_never_writes_to_benchmarks(tmp_path: Path) -> None:
    bench = PROJECT_ROOT / "benchmarks"

    def snapshot() -> dict[str, str]:
        return {
            str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(bench.rglob("*"))
            if p.is_file()
        }

    before = snapshot()
    _bakeoff(tmp_path, lambda w, s, r, g: _state(), [CANDIDATE], [item()])
    assert snapshot() == before


def test_summary_rows() -> None:
    a = script._base("m", item(), "ok").model_copy(
        update={"scored": True, "verdict_ok": True, "expected_found": [f.PAPER_A], "cost_usd": 0.2}
    )
    b = script._base("m", item(id="dev-02"), "ok").model_copy(
        update={"schema_failures": 3, "tool_errors": 2, "cost_usd": 0.4}
    )
    (row,) = script.summarize([a, b, script._base("m", item(id="x"), "skipped")])
    assert row["runs"] == 2 and row["score"] == 1 and row["verdict_ok"] == 1
    assert row["schema_failures"] == 3 and row["tool_errors"] == 2
    assert row["mean_cost_usd"] == pytest.approx(0.3)
    assert Source.LOCAL_KB  # keep import used


def test_default_sources_leave_out_semantic_scholar() -> None:
    args = script.build_parser().parse_args(
        ["--models", CANDIDATE, "--budget-per-run", "0.1", "--max-total", "1"]
    )
    assert args.sources == "local_kb,arxiv,openalex"
    assert [s.value for s in script.parse_sources(args.sources)] == [
        "local_kb", "arxiv", "openalex"]  # fmt: skip
    assert script.parse_sources("all") is None  # all four
    assert [s.value for s in script.parse_sources("semantic_scholar")] == ["semantic_scholar"]
