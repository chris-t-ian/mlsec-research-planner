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


def test_budget_precheck_warns_instead_of_refusing() -> None:  # was: refuses (D47)
    assert script.check_budget(SETTINGS, 2, 3, 0.1, 0.6) is None  # exactly fits
    warning = script.check_budget(SETTINGS, 2, 3, 0.1, 0.5)
    assert warning and "exceeds --max-total" in warning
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
    assert d.critic.llm.model == SETTINGS.models.critic
    # the runnable itself is built on the candidate, not only the label
    assert d.literature_worker.llm.llm._model.bound.model_name == CANDIDATE  # type: ignore[attr-defined]
    assert d.budget_guard.worker_llm.llm._model.bound.model_name == CANDIDATE  # type: ignore[attr-defined]
    assert d.planner.llm.llm._model.model_name == SETTINGS.models.main  # type: ignore[attr-defined]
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
    assert log == [CANDIDATE, OTHER, CANDIDATE, OTHER]  # idea-major, models innermost (D47)
    assert [r.outcome for r in recs] == ["ok"] * 4
    r = recs[0]
    assert r.scored and r.cost_usd == pytest.approx(0.01) and r.status == "completed"
    assert set(r.per_node) == {"literature_worker", "judge"}
    out = tmp_path / "out"
    assert (out / f"{CANDIDATE.replace('/', '_')}__dev-01__r1.json").exists()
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
    assert seen[0][0] == "bakeoff-cand_worker-20260101-dev-01-r1-t"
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


# ------------------------------------------------------------------ repeats and the cap


def test_repeats_run_every_idea_n_times_with_indexed_names(tmp_path: Path) -> None:
    seen: list[str] = []

    def runner(w: Any, s: Any, run_id: str, gate: Any) -> Any:
        seen.append(run_id)
        return _state()

    log: list[str] = []
    recs = script.run_bakeoff(
        SETTINGS,
        [CANDIDATE],
        [item(), item(id="dev-02")],
        budget_per_run=0.1,
        max_total=10.0,
        out=tmp_path / "out",
        wiring_factory=_factory(log),
        graph_runner=runner,
        stamp="t",
        repeats=2,
    )
    assert [(r.idea_id, r.repeat) for r in recs] == [
        ("dev-01", 1),
        ("dev-02", 1),
        ("dev-01", 2),
        ("dev-02", 2),
    ]  # fmt: skip  (D47)
    assert len(set(seen)) == 4  # distinct run ids and checkpoint files per repeat
    stem = CANDIDATE.replace("/", "_")
    for name in ("dev-01__r1", "dev-01__r2", "dev-02__r1", "dev-02__r2"):
        assert (tmp_path / "out" / f"{stem}__{name}.json").exists()
    (row,) = script.summarize(recs)
    assert row["runs"] == 4


def test_cumulative_cap_is_checked_before_every_repeat(tmp_path: Path) -> None:
    runner = lambda w, s, run_id, gate: _state(usd=0.09)  # noqa: E731
    log: list[str] = []
    recs = script.run_bakeoff(
        SETTINGS,
        [CANDIDATE],
        [item()],
        budget_per_run=0.1,
        max_total=0.25,
        out=tmp_path / "out",
        wiring_factory=_factory(log),
        graph_runner=runner,
        stamp="t",
        repeats=4,
    )
    assert [r.outcome for r in recs] == ["ok", "ok", "skipped", "skipped"]
    assert [r.repeat for r in recs] == [1, 2, 3, 4] and len(log) == 2


def test_budget_precheck_counts_repeats() -> None:
    assert script.check_budget(SETTINGS, 2, 3, 0.1, 1.2, repeats=2) is None  # exactly fits
    warning = script.check_budget(SETTINGS, 2, 3, 0.1, 1.1, repeats=2)  # was an error (D47)
    assert warning and "exceeds --max-total" in warning
    with pytest.raises(script.BakeoffSetupError, match="repeats"):
        script.check_budget(SETTINGS, 1, 1, 0.1, 1.0, repeats=0)


# ------------------------------------------------------------------ model params


def test_parse_model_params() -> None:
    got = script.parse_model_params([f"{CANDIDATE}:reasoning_effort=low"], [CANDIDATE, OTHER])
    assert got == {CANDIDATE: {"reasoning_effort": "low"}}
    assert script.parse_model_params([], [CANDIDATE]) == {}


@pytest.mark.parametrize(
    "spec",
    [
        f"{CANDIDATE}:temperature=0",  # unknown key
        f"{CANDIDATE}:reasoning_effort=extreme",  # bad value
        f"{OTHER}:reasoning_effort=low",  # not a candidate
        "no-equals-sign",
    ],
)
def test_bad_model_param_is_refused_before_any_run(spec: str) -> None:
    with pytest.raises(script.BakeoffSetupError):
        script.parse_model_params([spec], [CANDIDATE])


def _chat_with_fake_transport(sent: list[dict[str, Any]]) -> Any:
    import httpx
    from langchain_core.tools import tool
    from langchain_openai import ChatOpenAI

    from mlsec_planner.llm import ChatToolCallingLLM

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        body = {
            "id": "x",
            "object": "chat.completion",
            "created": 0,
            "model": CANDIDATE,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "ok"},
                }
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
        return httpx.Response(200, json=body)

    @tool
    def search(query: str) -> str:
        """Search."""
        return query

    chat = ChatOpenAI(
        model=CANDIDATE,
        api_key=SecretStr("k"),
        base_url="https://example.invalid/v1",
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    return ChatToolCallingLLM(chat.bind_tools([search]), model_name=CANDIDATE)


def test_reasoning_effort_reaches_the_request_body_on_a_fake_transport() -> None:
    from langchain_core.messages import HumanMessage

    sent: list[dict[str, Any]] = []
    llm = _chat_with_fake_transport(sent)
    script.apply_model_params(llm, {"reasoning_effort": "low"})
    llm.invoke_messages([HumanMessage("hi")])
    assert sent[0]["reasoning"] == {"effort": "low"}

    sent2: list[dict[str, Any]] = []
    plain = _chat_with_fake_transport(sent2)
    script.apply_model_params(plain, {})  # no params: body untouched
    plain.invoke_messages([HumanMessage("hi")])
    assert "reasoning" not in sent2[0]


def test_model_params_are_in_memory_only() -> None:
    before = SETTINGS.model_dump_json()
    llm = _chat_with_fake_transport([])
    script.apply_model_params(llm, {"reasoning_effort": "low"})
    assert SETTINGS.model_dump_json() == before


# ------------------------------------------------------------------ retrieval metric


def test_expected_paper_in_literature_but_not_in_judge_context_counts() -> None:
    state = _state(
        literature=f.merged(papers=[f.paper(f.PAPER_A)], passages=[f.passage()]),
        judge_context=f.judge_context(papers=[f.paper(f.PAPER_B)], passages=[]),
        assessment=f.assessment(
            judgement=f.novelty_out(closest_work=[f.closest_work_data(paper_id=f.PAPER_B)])
        ),
    )
    rec = script.record_from_state("m", item(), state, 0, 1.0)
    assert rec.expected_retrieved == [f.PAPER_A]  # retrieved ...
    assert rec.expected_found == []  # ... though the judge never cited it


def test_expected_paper_missing_from_literature_does_not_count() -> None:
    state = _state(literature=f.merged(papers=[f.paper(f.PAPER_B)], passages=[]))
    assert script.record_from_state("m", item(), state, 0, 1.0).expected_retrieved == []
    no_lit = _state(literature=None)
    assert script.record_from_state("m", item(), no_lit, 0, 1.0).expected_retrieved == []


def test_summary_retrieval_excludes_items_without_expected_ids_and_orders_columns() -> None:
    a = script._base("m", item(), "ok").model_copy(
        update={
            "expected_retrieved": [f.PAPER_A],
            "tool_calls": 4,
            "schema_failures": 1,
            "tool_errors": 2,
            "cost_usd": 0.1,
        }
    )
    b = script._base("m", item(id="d2"), "ok").model_copy(
        update={"tool_calls": 6, "tool_errors": 0, "cost_usd": 0.3}
    )
    c = script._base("m", item(id="d3", expected_ids=[]), "ok")  # no expected ids: excluded
    (row,) = script.summarize([a, b, c])
    assert (row["expected_retrieved"], row["expected_retrieved_n"]) == (1, 2)
    assert row["schema_failure_rate"] == pytest.approx(0.1)
    assert (row["tool_errors_min"], row["tool_errors_max"]) == (0, 2)
    assert (row["max_cost_usd"], row["total_cost_usd"]) == (pytest.approx(0.3), pytest.approx(0.4))
    header = script.render_markdown([row], 0.4, 1.0).splitlines()[0]
    order = ["schema", "tool errors", "expected retrieved", "cost", "verdict", "judge-citation"]
    assert [header.index(k) for k in order] == sorted(header.index(k) for k in order)


# ------------------------------------------------------------------ dry run


def _main(monkeypatch: pytest.MonkeyPatch, settings: Settings, *argv: str) -> int:
    monkeypatch.setattr(script, "get_settings", lambda: settings)
    monkeypatch.setattr(script, "configure_logging", lambda level: None)  # no global log changes

    def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("dry run must not build clients or run the graph")

    monkeypatch.setattr(script, "default_wiring_factory", boom)
    monkeypatch.setattr(script, "run_bakeoff", boom)
    monkeypatch.setattr(script, "_load_e2e", boom)
    return int(script.main(list(argv)))


def test_dry_run_prints_the_plan_and_makes_no_call(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    rc = _main(
        monkeypatch, SETTINGS,
        "--models", f"{CANDIDATE},{OTHER}", "--ideas", "dev-01,dev-02", "--repeats", "2",
        "--budget-per-run", "0.15", "--max-total", "1.50", "--dry-run",
        "--model-param", f"{CANDIDATE}:reasoning_effort=low", "--out", str(tmp_path / "o"),
    )  # fmt: skip
    out = capsys.readouterr().out
    assert rc == 0
    assert "planned runs: 8" in out and "$1.20" in out and "reasoning_effort" in out
    assert "local_kb, arxiv, openalex" in out
    assert not (tmp_path / "o").exists()


def test_dry_run_missing_price_is_a_friendly_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = _main(
        monkeypatch, SETTINGS,
        "--models", f"{CANDIDATE},new/unpriced-20260101", "--budget-per-run", "0.15",
        "--max-total", "1.50", "--dry-run",
    )  # fmt: skip
    err = capsys.readouterr().err
    assert rc == 2
    assert "missing price" in err and "new/unpriced-20260101" in err
    assert "Traceback" not in err


def test_dry_run_flags_critic_clash_and_bad_param(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clash = SETTINGS.models.critic.split("/", 1)[0] + "/clash-20260101"
    priced = SETTINGS.model_copy(
        update={
            "models": SETTINGS.models.model_copy(
                update={"prices": {**SETTINGS.models.prices, clash: _PRICE}}
            )
        }
    )
    common = ["--budget-per-run", "0.15", "--max-total", "1.50", "--dry-run", "--ideas", "dev-01"]
    assert _main(monkeypatch, priced, "--models", f"{CANDIDATE},{clash}", *common) == 0
    out = capsys.readouterr().out
    assert "planned runs: 1" in out and "same provider as critic" in out
    rc = _main(
        monkeypatch, priced, "--models", CANDIDATE, *common, "--model-param",
        f"{CANDIDATE}:top_k=3",
    )  # fmt: skip
    assert rc == 2 and "unknown key" in capsys.readouterr().err


def test_dry_run_refuses_a_disabled_source(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    off = SETTINGS.model_copy(
        update={
            "sources": SETTINGS.sources.model_copy(
                update={"openalex": SETTINGS.sources.openalex.model_copy(update={"enabled": False})}
            )
        }
    )
    rc = _main(
        monkeypatch, off, "--models", CANDIDATE, "--budget-per-run", "0.15", "--max-total", "1",
        "--dry-run", "--ideas", "dev-01",
    )  # fmt: skip
    assert rc == 2 and "openalex" in capsys.readouterr().err


# ------------------------------------------------------------------ block order and block cap (D47)


def _order_run(tmp_path: Path, models: list[str], ids: list[str], repeats: int, **kw: Any):
    seen: list[tuple[str, str, int]] = []
    cur: list[str] = []

    def factory(settings: Settings, model: str, path: Path) -> tuple[Any, Any]:
        cur.append(model)
        return object(), script.SchemaCounter()

    def runner(w: Any, s: Any, run_id: str, gate: Any) -> Any:
        seen.append((cur[-1], run_id.split("-r")[0].rsplit("-", 1)[-1], 0))
        return kw.get("state", _state)()

    recs = script.run_bakeoff(
        SETTINGS,
        models,
        [item(id=i) for i in ids],
        budget_per_run=kw.get("budget", 0.1),
        max_total=kw.get("max_total", 10.0),
        out=tmp_path / "out",
        wiring_factory=factory,
        graph_runner=runner,
        stamp="t",
        repeats=repeats,
    )
    return recs, seen


def test_order_is_repeat_major_then_idea_then_models(tmp_path: Path) -> None:
    recs, _ = _order_run(tmp_path, [CANDIDATE, OTHER], ["dev-01", "dev-02"], 2)
    assert [(r.repeat, r.idea_id, r.model) for r in recs] == [
        (rep, idea, m)
        for rep in (1, 2)
        for idea in ("dev-01", "dev-02")
        for m in (CANDIDATE, OTHER)
    ]


def test_cap_stops_before_a_block_and_all_models_have_equal_sets(tmp_path: Path) -> None:
    # 2 models, block cost 0.2, each run costs 0.09: blocks 1 and 2 fit (0.0, 0.18 + 0.2 <= 0.4
    # ok), block 3 would need 0.36 + 0.2 > 0.4 -> stop. Two blocks of three, round 1 incomplete.
    recs, seen = _order_run(
        tmp_path,
        [CANDIDATE, OTHER],
        ["dev-01", "dev-02", "dev-03"],
        2,
        max_total=0.4,
        state=lambda: _state(usd=0.09),
    )
    assert len(seen) == 4
    ran = script.completed_sets(recs, [CANDIDATE, OTHER])
    assert ran[CANDIDATE] == ran[OTHER] == {("dev-01", 1), ("dev-02", 1)}
    skipped = [r for r in recs if r.outcome == "skipped"]
    assert len(skipped) == 8 and {r.error for r in skipped} == {"max-total reached"}
    data = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert data["blocks"] == {
        "complete_rounds": 0,
        "blocks_run": 2,
        "blocks_planned": 6,
        "blocks_in_last_partial_round": 2,
        "stop_reason": "cap",
        "equal_completed_sets": True,
    }
    md = (tmp_path / "out" / "summary.md").read_text()
    assert "Complete rounds: 0 of 2" in md and "idea blocks run: 2 of 6" in md
    assert "Stop reason: cap" in md and "sets are equal for every model: yes" in md


def test_no_stop_inside_a_block_even_when_spend_exceeds_the_cap(tmp_path: Path) -> None:
    # block cost 0.2 <= 0.25 at spent 0; the second run starts at spent 0.1 and the block still
    # completes (no per-run check); the next block (0.2 + 0.2 > 0.25) is refused.
    recs, seen = _order_run(
        tmp_path, [CANDIDATE, OTHER], ["dev-01", "dev-02"], 1, max_total=0.25,
        state=lambda: _state(usd=0.1),
    )  # fmt: skip
    assert len(seen) == 2
    assert [r.outcome for r in recs] == ["ok", "ok", "skipped", "skipped"]


def test_raised_run_is_charged_and_counts_as_completed(tmp_path: Path) -> None:
    def boom() -> Any:
        raise RuntimeError("x")

    recs, _ = _order_run(
        tmp_path, [CANDIDATE, OTHER], ["dev-01", "dev-02"], 1, max_total=0.3, state=boom
    )
    # block 1: both raise, charged 0.2; block 2 needs 0.4 > 0.3 -> stop
    assert [r.outcome for r in recs] == ["failed", "failed", "skipped", "skipped"]
    data = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert data["spent_usd"] == pytest.approx(0.2) and data["blocks"]["stop_reason"] == "cap"


def test_clash_skipped_model_is_excluded_from_the_block_cost(tmp_path: Path) -> None:
    clash = SETTINGS.models.critic.split("/", 1)[0] + "/some-worker"
    # one active model: block cost 0.1, so two blocks fit under 0.25 with 0.09 runs
    recs, seen = _order_run(
        tmp_path, [clash, OTHER], ["dev-01", "dev-02"], 1, max_total=0.25,
        state=lambda: _state(usd=0.09),
    )  # fmt: skip
    assert len(seen) == 2
    assert [(r.model, r.outcome) for r in recs if r.model == OTHER] == [(OTHER, "ok")] * 2
    data = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert data["blocks"]["stop_reason"] == "done" and data["blocks"]["complete_rounds"] == 1


def test_equal_completed_sets_helper_detects_a_difference() -> None:
    a = script._base("m1", item(), "ok", None, 1)
    assert script._equal_completed_sets([a], ["m1", "m2"]) is False
    b = script._base("m2", item(), "ok", None, 1)
    assert script._equal_completed_sets([a, b], ["m1", "m2"])


def test_dry_run_prints_order_blocks_and_warns_instead_of_refusing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    rc = _main(
        monkeypatch, SETTINGS,
        "--models", f"{CANDIDATE},{OTHER}", "--ideas", "dev-01,dev-02", "--repeats", "2",
        "--budget-per-run", "0.15", "--max-total", "0.7", "--dry-run", "--out", str(tmp_path / "o"),
    )  # fmt: skip
    out = capsys.readouterr().out
    assert rc == 0
    assert "repeat-major" in out and "blocks (repeat, idea): 4" in out
    assert "per-block worst case $0.30" in out and "fit under the cap at worst case: 2 of 4" in out
    assert "warning:" in out and "exceeds --max-total" in out


# ------------------------------------------------------------------ judge failures (D48)


def _failed_judge_state() -> Any:
    return f.planner_state(
        assessment=None,
        design=None,
        critic=None,
        llm_calls=[
            f.llm_call(node="literature_worker", usd=0.01),
            f.llm_call(node="judge", usd=0.0),
        ],
        report=f.research_report(
            status=RunStatus.FAILED, assessment=None, design=None, critic=None
        ),
    )


def test_judge_failed_needs_judge_ran_no_assessment_and_failed_status() -> None:
    rec = script.record_from_state("m", item(), _failed_judge_state(), 0, 1.0)
    assert rec.judge_failed and rec.verdict is None and not rec.scored
    # budget stop in the judge is not a validation failure
    budget = f.planner_state(
        assessment=None,
        llm_calls=[f.llm_call(node="judge")],
        report=f.research_report(status=RunStatus.BUDGET_EXHAUSTED, assessment=None),
    )
    assert not script.record_from_state("m", item(), budget, 0, 1.0).judge_failed
    # judge never ran (failed in a worker): not a judge failure
    no_judge = f.planner_state(
        assessment=None,
        llm_calls=[f.llm_call(node="literature_worker")],
        report=f.research_report(status=RunStatus.FAILED, assessment=None),
    )
    assert not script.record_from_state("m", item(), no_judge, 0, 1.0).judge_failed
    assert not script.record_from_state("m", item(), _state(), 0, 1.0).judge_failed


def test_summary_excludes_judge_failures_from_verdict_and_score_denominators() -> None:
    good = script._base("m", item(), "ok").model_copy(
        update={"verdict_ok": True, "scored": True, "tool_calls": 2, "cost_usd": 0.1}
    )
    bad = script._base("m", item(id="dev-02"), "ok").model_copy(
        update={"judge_failed": True, "tool_calls": 3, "tool_errors": 1, "cost_usd": 0.2}
    )
    (row,) = script.summarize([good, bad])
    assert (row["runs"], row["judge_failures"], row["judged_n"]) == (2, 1, 1)
    assert (row["verdict_ok"], row["score"]) == (1, 1)
    assert (row["tool_calls"], row["tool_errors"]) == (5, 1)  # still count all runs
    assert row["total_cost_usd"] == pytest.approx(0.3)
    md = script.render_markdown([row], 0.3, 1.0)
    assert "judge failures" in md and "| 1 | 1/1 | 1/1 |" in md


def test_loop_marks_judge_failure_and_writes_it(tmp_path: Path) -> None:
    runner = lambda w, s, run_id, gate: _failed_judge_state()  # noqa: E731
    recs, _ = _bakeoff(tmp_path, runner, [CANDIDATE], [item()])
    assert recs[0].judge_failed
    data = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert data["models"][0]["judge_failures"] == 1


def test_summarize_only_rebuilds_from_records_and_derives_old_field(tmp_path: Path) -> None:
    runner = lambda w, s, run_id, gate: _state()  # noqa: E731
    _bakeoff(tmp_path, runner, [CANDIDATE], [item(), item(id="dev-02")])
    out = tmp_path / "out"
    old = json.loads((out / "summary.json").read_text())
    # an older record: no judge_failed key, failed judge by status / verdict / per_node
    p = out / f"{CANDIDATE.replace('/', '_')}__dev-02__r1.json"
    rec = json.loads(p.read_text())
    rec.pop("judge_failed")
    rec.update(status="failed", verdict=None, verdict_ok=False, scored=False)
    p.write_text(json.dumps(rec))
    (out / "summary.md").write_text("stale")
    records = script.summarize_only(out)
    assert sorted(r.judge_failed for r in records) == [False, True]
    new = json.loads((out / "summary.json").read_text())
    assert new["models"][0]["judge_failures"] == 1
    assert new["spent_usd"] == old["spent_usd"] and new["blocks"]["stop_reason"] == "done"
    assert "judge failures" in (out / "summary.md").read_text()


def test_summarize_only_main_makes_no_call_and_needs_no_other_args(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = lambda w, s, run_id, gate: _state()  # noqa: E731
    _bakeoff(tmp_path, runner, [CANDIDATE], [item()])
    monkeypatch.setattr(script, "get_settings", lambda: pytest.fail("settings must not load"))
    assert script.main(["--summarize-only", str(tmp_path / "out")]) == 0
    assert "judge failures" in capsys.readouterr().out
    assert script.main(["--summarize-only", str(tmp_path / "missing")]) == 2
    with pytest.raises(SystemExit):
        script.main(["--models", CANDIDATE])  # real runs still need the other options
