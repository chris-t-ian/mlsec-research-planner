"""scripts/run_deepeval.py offline: fixture states built here (no real run dir), fake grader
LLM, no network. Tests that run real DeepEval metrics skip when deepeval is not installed."""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import sqlite3
import subprocess
import sys
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from types import ModuleType
from typing import Any

import contract_factories as f
import pytest
from pydantic import BaseModel

from mlsec_planner.agent.planner.llm_client import LLMClientDeps
from mlsec_planner.config import PROJECT_ROOT, ModelPrice, Settings
from mlsec_planner.llm import AttemptHooks, LLMCallError
from mlsec_planner.models import TokenUsage

SCRIPT = PROJECT_ROOT / "scripts" / "run_deepeval.py"
IDEA = "Does Gen-LRA work against TVAE trained on Adult?"
BENCH = f"""
- id: dev-01
  idea: {IDEA}
  expected_verdict: partially_done
  acceptable_verdicts: [partially_done]
  expected_ids: [{f.PAPER_A}]
  neighbor_ids: []
  expected_topic: membership_inference
  why: Paper A runs the attack; TVAE is not evaluated.
- id: dev-02
  idea: Is there an idea without prior work?
  expected_verdict: no_prior_work_found
  acceptable_verdicts: [no_prior_work_found]
  expected_ids: []
  neighbor_ids: []
  expected_topic: membership_inference
  why: Nothing found.
"""
STAMP = "20990101-000000"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_deepeval_under_test", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


script = _load()


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("network access in an offline test")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture(autouse=True)
def _restore_deepeval_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in script.DEEPEVAL_ENV:  # load_deepeval sets them; teardown restores
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(autouse=True)
def _cheap_cost_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """No tokenizer file: 4 characters per token."""

    def cm(settings: Settings, model: str) -> Any:
        return script.CostModel(
            model=model,
            price=ModelPrice(usd_per_1m_in=1.0, usd_per_1m_out=1.0),
            max_tokens=100,
            count_tokens=lambda t: len(t) // 4 + 1,
        )

    monkeypatch.setattr(script, "cost_model", cm)


# --------------------------------------------------------------------------- fixtures


def _state(item_id: str, repeat: int, idea: str = IDEA) -> dict:
    return f.planner_state(
        run_id=f"eval-{item_id}-r{repeat}-{STAMP}",
        idea=idea,
        report=f.research_report(run_id=f"eval-{item_id}-r{repeat}-{STAMP}", idea=idea),
    )


def _run_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    runs: Sequence[tuple[str, int, str]] = (("dev-01", 1, "ok"), ("dev-01", 2, "ok")),
    ideas: dict[str, str] | None = None,
) -> Path:
    """Records + empty checkpoint files; read_final_state returns the fixture state."""
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    states: dict[str, dict] = {}
    for item_id, repeat, outcome in runs:
        rec = {"item_id": item_id, "repeat": repeat, "outcome": outcome, "status": "completed"}
        (run_dir / f"{item_id}__r{repeat}.json").write_text(json.dumps(rec))
        if outcome == "ok":
            cp = run_dir / f"eval-{item_id}-r{repeat}-{STAMP}.checkpoints.sqlite"
            cp.write_bytes(b"")
            idea = (ideas or {}).get(item_id, IDEA)
            states[cp.name] = _state(item_id, repeat, idea)
    monkeypatch.setattr(script, "read_final_state", lambda p: states[p.name])
    return run_dir


def _bench(tmp_path: Path, name: str = "dev.yaml") -> Path:
    path = tmp_path / name
    path.write_text(BENCH)
    return path


def _schema_answer(schema: type[BaseModel], verdicts: Sequence[str]) -> BaseModel:
    fields = set(schema.model_fields)
    if "truths" in fields:
        return schema.model_validate({"truths": [f.TEXT_A]})
    if "claims" in fields:
        return schema.model_validate({"claims": ["claim one", "claim two"]})
    if "verdicts" in fields:
        return schema.model_validate(
            {"verdicts": [{"verdict": v, "reason": "fake"} for v in verdicts]}
        )
    if "reason" in fields:
        return schema.model_validate({"reason": "fake reason"})
    raise AssertionError(f"unexpected schema {schema.__name__}")


class FakeLLM:
    """HookableStructuredLLM: answers every DeepEval schema, runs the budget hooks."""

    def __init__(
        self,
        fail_on: str | None = None,
        input_tokens: int = 1000,
        faith_verdicts: Sequence[str] = ("yes", "no"),
    ) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.fail_on = fail_on
        self.input_tokens = input_tokens
        self.faith_verdicts = list(faith_verdicts)

    def invoke_structured(
        self,
        schema: type[BaseModel],
        system: str,
        user: str,
        *,
        hooks: AttemptHooks | None = None,
        history: Sequence[Any] = (),
    ) -> tuple[BaseModel, TokenUsage]:
        if hooks is not None:
            hooks.before(1)
        usage = TokenUsage(
            input_tokens=self.input_tokens,
            output_tokens=100,
            total_tokens=self.input_tokens + 100,
        )
        if hooks is not None:
            hooks.after(1, usage, 0.01)
        self.calls.append((schema.__module__, system, user))
        if self.fail_on and self.fail_on in schema.__module__:
            raise LLMCallError("fake failure")
        # faithfulness: claim 1 supported, claim 2 contradicted -> 0.5
        # contextual precision: node 1 irrelevant, node 2 relevant -> 0.5
        verdicts = self.faith_verdicts if "faithfulness" in schema.__module__ else ["no", "yes"]
        return _schema_answer(schema, verdicts), usage


def _factory(llm: FakeLLM) -> Any:
    def make(settings: Settings, model: str) -> LLMClientDeps:
        return LLMClientDeps(
            llm=llm,
            model=model,
            price=ModelPrice(usd_per_1m_in=1.0, usd_per_1m_out=1.0),
            max_tokens=100,
            count_tokens=lambda t: len(t) // 4 + 1,
        )

    return make


def _no_deepeval() -> Any:
    raise AssertionError("deepeval must not be loaded")


def _main(argv: list[str], **kw: Any) -> int:
    kw.setdefault("settings", Settings())
    kw.setdefault("deepeval_loader", _no_deepeval)
    kw.setdefault("llm_factory", lambda s, m: (_ for _ in ()).throw(AssertionError("no LLM")))
    return script.main(argv, **kw)


# --------------------------------------------------------------------------- deepeval import


def test_env_set_before_deepeval_import(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, str | None]] = []

    class Mod:
        DeepEvalBaseLLM = FaithfulnessMetric = ContextualPrecisionMetric = LLMTestCase = object

    def fake_import(name: str) -> Any:
        seen.append({k: os.environ.get(k) for k in script.DEEPEVAL_ENV})
        return Mod

    monkeypatch.setattr(script.importlib, "import_module", fake_import)
    script.load_deepeval()
    assert seen and all(s == script.DEEPEVAL_ENV for s in seen)
    assert script.DEEPEVAL_ENV["DEEPEVAL_DISABLE_DOTENV"] == "1"
    assert script.DEEPEVAL_ENV["DEEPEVAL_TELEMETRY_OPT_OUT"] == "1"


def test_env_overrides_a_falsy_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPEVAL_DISABLE_DOTENV", "0")
    monkeypatch.setattr(script.importlib, "import_module", lambda name: type("M", (), {}))
    with pytest.raises(AttributeError):
        script.load_deepeval()
    assert os.environ["DEEPEVAL_DISABLE_DOTENV"] == "1"


def test_script_import_does_not_import_deepeval() -> None:
    code = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('m', {str(SCRIPT)!r})\n"
        "mod = importlib.util.module_from_spec(spec); sys.modules['m'] = mod\n"
        "spec.loader.exec_module(mod)\n"
        "assert not [m for m in sys.modules if m.split('.')[0] == 'deepeval'], 'imported'\n"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith("DEEPEVAL")}
    res = subprocess.run(
        [sys.executable, "-c", code], cwd=PROJECT_ROOT, env=env, capture_output=True, text=True
    )
    assert res.returncode == 0, res.stderr[-500:]


# --------------------------------------------------------------------------- dry run, guards


def test_dry_run_counts_cases_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _run_dir(
        tmp_path,
        monkeypatch,
        runs=[("dev-01", 1, "ok"), ("dev-01", 2, "failed"), ("dev-02", 1, "ok")],
        ideas={"dev-02": "Is there an idea without prior work?"},
    )
    before = sorted(p.name for p in run_dir.iterdir())
    argv = ["--run-dir", str(run_dir), "--max-total", "0.5", "--dry-run"]
    assert _main([*argv, "--benchmark", str(_bench(tmp_path))]) == 0
    out = capsys.readouterr().out
    assert "faithfulness: 2 cases; not applicable: run failed x1" in out
    assert "contextual_precision: 1 cases; not applicable: run failed x1, item has no " in out
    assert "worst case: $" in out and "tool correctness: not scored" in out
    assert sorted(p.name for p in run_dir.iterdir()) == before


def test_make_plan_worst_case_from_tokens_and_prices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = _run_dir(tmp_path, monkeypatch, runs=[("dev-01", 1, "ok")])
    labels = {i.id: i for i in script.load_benchmark(_bench(tmp_path))}
    cases = script.build_cases(
        script.load_runs(run_dir, script.load_records(run_dir, None)), labels
    )
    cm = script.cost_model(Settings(), "m")
    plan = script.make_plan(run_dir, cases, cm, 3, 1.0, run_dir)
    expected = 0.0
    for case in cases[0].cases.values():
        prompts = script.call_prompt_tokens(case, cm.count_tokens, cm.max_tokens)
        assert len(prompts) == (4 if case.metric == "faithfulness" else 2)
        expected += sum((p + 100) * 1.0 / 1e6 for p in prompts)
    assert plan.worst_case_one_attempt_usd == pytest.approx(expected, abs=1e-6)
    assert plan.worst_case_all_attempts_usd == pytest.approx(3 * expected, abs=1e-6)


def test_test_benchmark_refused_before_opening(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "test.yaml"  # never created: the guard comes before any read
    argv = ["--run-dir", str(tmp_path), "--max-total", "1", "--benchmark", str(missing)]
    assert _main([*argv, "--dry-run"]) == 2
    assert script.TEST_SET_NOTICE in capsys.readouterr().out


@pytest.mark.parametrize(
    ("runs", "ideas"),
    [
        ([("test-01", 1, "ok")], None),  # test id
        ([("dev-07", 1, "ok")], None),  # not in the label benchmark
        ([("dev-01", 1, "ok")], {"dev-01": "A different idea from another benchmark?"}),
    ],
)
def test_records_not_from_label_benchmark_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    runs: list[tuple[str, int, str]],
    ideas: dict[str, str] | None,
) -> None:
    run_dir = _run_dir(tmp_path, monkeypatch, runs=runs, ideas=ideas)
    argv = ["--run-dir", str(run_dir), "--max-total", "1", "--dry-run"]
    argv += ["--benchmark", str(_bench(tmp_path))]
    assert _main(argv) == 2
    assert script.TEST_SET_NOTICE in capsys.readouterr().err
    assert _main([*argv, "--allow-test-set"]) == 0  # Chris only


def test_existing_output_never_overwritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _run_dir(tmp_path, monkeypatch)
    (run_dir / "deepeval.json").write_text("{}")
    argv = ["--run-dir", str(run_dir), "--max-total", "1", "--dry-run"]
    assert _main([*argv, "--benchmark", str(_bench(tmp_path))]) == 2
    assert "exists" in capsys.readouterr().err
    assert (run_dir / "deepeval.json").read_text() == "{}"


def test_ideas_filter_and_unknown_idea(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _run_dir(tmp_path, monkeypatch)
    argv = ["--run-dir", str(run_dir), "--max-total", "1", "--dry-run"]
    argv += ["--benchmark", str(_bench(tmp_path))]
    assert _main([*argv, "--ideas", "dev-05"]) == 2
    assert "no records for ['dev-05']" in capsys.readouterr().err
    assert script.load_records(run_dir, ["dev-01"])[0].item_id == "dev-01"


def test_read_final_state_reads_a_real_checkpoint_read_only(tmp_path: Path) -> None:
    from langgraph.checkpoint.base import empty_checkpoint
    from langgraph.checkpoint.sqlite import SqliteSaver

    from mlsec_planner.agent.planner.checkpoint import _make_serde

    path = tmp_path / "eval-dev-01-r1-x.checkpoints.sqlite"
    with closing(sqlite3.connect(path, check_same_thread=False)) as conn:
        saver = SqliteSaver(conn, serde=_make_serde())
        saver.setup()
        cp = empty_checkpoint()
        cp["channel_values"] = {"idea": IDEA, "judge_context": f.judge_context()}
        config = {"configurable": {"thread_id": "t", "checkpoint_ns": ""}}
        saver.put(config, cp, {}, {})
    mtime = path.stat().st_mtime_ns
    values = script.read_final_state(path)
    assert isinstance(values, dict)
    assert values["idea"] == IDEA
    assert values["judge_context"] == f.judge_context()
    assert path.stat().st_mtime_ns == mtime
    bad = tmp_path / "bad.sqlite"
    bad.write_text("not a database")
    assert script.read_final_state(bad).startswith("cannot read checkpoint")


# --------------------------------------------------------------------------- scoring (deepeval)


def _real_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    llm: FakeLLM,
    max_total: str = "1.0",
    runs: Sequence[tuple[str, int, str]] = (("dev-01", 1, "ok"), ("dev-01", 2, "ok")),
    extra: Sequence[str] = (),
) -> tuple[int, Path]:
    pytest.importorskip("deepeval")  # skipped when the eval group is not installed
    run_dir = _run_dir(tmp_path, monkeypatch, runs=runs)
    out = tmp_path / "out"
    argv = ["--run-dir", str(run_dir), "--max-total", max_total, "--out", str(out)]
    argv += ["--benchmark", str(_bench(tmp_path)), "--resamples", "50", *extra]
    code = _main(argv, deepeval_loader=script.load_deepeval, llm_factory=_factory(llm))
    return code, out


def test_scores_with_fake_grader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    llm = FakeLLM()
    code, out = _real_run(tmp_path, monkeypatch, llm)
    assert code == 0
    assert os.environ["DEEPEVAL_DISABLE_DOTENV"] == "1"
    payload = json.loads((out / "deepeval.json").read_text())
    assert payload["stop_reason"] == "done"
    assert [(r["item_id"], r["repeat"]) for r in payload["runs"]] == [("dev-01", 1), ("dev-01", 2)]
    for run in payload["runs"]:
        faith = run["metrics"]["faithfulness"]
        prec = run["metrics"]["contextual_precision"]
        assert faith["status"] == "ok" and faith["score"] == pytest.approx(0.5)
        assert prec["status"] == "ok" and prec["score"] == pytest.approx(0.5)
        assert faith["reason"] == "fake reason"
        assert faith["cost_usd"] == pytest.approx(
            4 * 1100 / 1e6
        )  # truths, claims, verdicts, reason
        assert prec["cost_usd"] == pytest.approx(2 * 1100 / 1e6)  # verdicts, reason
        assert run["tools_called"] == {"local_kb": 1}
    assert payload["overall"]["faithfulness"]["estimate"] == pytest.approx(0.5)
    assert payload["overall"]["faithfulness"]["n_runs"] == 2
    assert payload["overall"]["faithfulness"]["low"] is None  # one item: no CI
    assert payload["per_item"]["dev-01"]["contextual_precision"] == {"n": 2, "mean": 0.5}
    assert payload["spent_usd"] == pytest.approx(12 * 1100 / 1e6)
    assert payload["n_calls"] == 12 == len(llm.calls)
    # every grader call: our system line, DeepEval's prompt as user text, passages in it
    assert all(system == script.SYSTEM for _, system, _ in llm.calls)
    assert any(f.TEXT_A in user for _, _, user in llm.calls)
    md = (out / "deepeval.md").read_text()
    assert "| faithfulness | 0.500, no CI (1 items, 2 runs) |" in md
    assert "## Limitations" in md and "do not spotlight" in md
    assert "'any of'" in md and "never goes over --max-total" in md


def test_cap_stops_before_any_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    llm = FakeLLM()
    code, out = _real_run(tmp_path, monkeypatch, llm, max_total="0.000001")
    assert code == 1 and llm.calls == []
    payload = json.loads((out / "deepeval.json").read_text())
    assert payload["stop_reason"] == "cap"
    statuses = {m["status"] for r in payload["runs"] for m in r["metrics"].values()}
    assert statuses == {"skipped"}
    assert payload["spent_usd"] == 0


def test_cap_reached_midway_skips_the_rest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # the first faithfulness case fits (single-attempt worst case ~$0.007), nothing after it
    llm = FakeLLM()
    code, out = _real_run(tmp_path, monkeypatch, llm, max_total="0.0075")
    payload = json.loads((out / "deepeval.json").read_text())
    first = payload["runs"][0]["metrics"]
    assert first["faithfulness"]["status"] == "ok"
    rest = [first["contextual_precision"], *payload["runs"][1]["metrics"].values()]
    assert {m["status"] for m in rest} == {"skipped"}
    assert payload["stop_reason"] == "cap"
    assert payload["spent_usd"] <= 0.0075
    assert code == 0


def test_failed_case_does_not_stop_the_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = FakeLLM(fail_on="contextual_precision")
    code, out = _real_run(tmp_path, monkeypatch, llm)
    assert code == 0
    payload = json.loads((out / "deepeval.json").read_text())
    for run in payload["runs"]:
        assert run["metrics"]["faithfulness"]["status"] == "ok"
        prec = run["metrics"]["contextual_precision"]
        assert prec["status"] == "error"
        assert prec["error"] == "GuardedLLMCallError: fake failure"  # LLMCallError text kept
        assert prec["cost_usd"] > 0  # the failed attempt is still counted
    assert payload["overall"]["contextual_precision"]["n_runs"] == 0


def test_grader_model_is_our_wrapper(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("deepeval")
    api = script.load_deepeval()
    llm = FakeLLM()
    grader = script.GuardedGrader(deps=_factory(llm)(Settings(), "vendor/model-1"), max_total=1.0)
    model = script.make_grader_model(api, grader)
    assert isinstance(model, api.base_llm)
    assert model.get_model_name() == "vendor/model-1"
    metric = script._metric(api, "faithfulness", model)
    assert metric.model is model and metric.using_native_model is False
    with pytest.raises(script.GraderError):
        model.generate("prompt without schema")


@pytest.mark.parametrize("name", ["Test.yaml", "TEST_set.yaml", "test.yaml"])
def test_test_benchmark_guard_ignores_case(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    assert script.is_test_set(Path(name)) and not script.is_test_set(Path("dev.yaml"))
    argv = ["--run-dir", str(tmp_path), "--max-total", "1", "--benchmark", str(tmp_path / name)]
    assert _main([*argv, "--dry-run"]) == 2
    assert script.TEST_SET_NOTICE in capsys.readouterr().out


def test_budget_exceeded_inside_measure_stops_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the pre-check passes (single-attempt worst case ~$0.007 <= $0.0075), but the first call
    # bills $0.0071, so guarded_call refuses the second attempt inside metric.measure()
    llm = FakeLLM(input_tokens=7000)
    code, out = _real_run(tmp_path, monkeypatch, llm, max_total="0.0075")
    assert code == 1
    assert len(llm.calls) == 1
    payload = json.loads((out / "deepeval.json").read_text())
    assert payload["stop_reason"] == "cap"
    first = payload["runs"][0]["metrics"]["faithfulness"]
    assert first["status"] == "skipped" and first["score"] is None
    assert first["reason"] == "max-total reached"
    assert first["cost_usd"] == pytest.approx(7100 / 1e6)  # the billed attempt is kept
    statuses = {m["status"] for r in payload["runs"] for m in r["metrics"].values()}
    assert statuses == {"skipped"}
    assert payload["spent_usd"] == pytest.approx(7100 / 1e6)
    assert payload["spent_usd"] <= 0.0075
    assert payload["overall"]["faithfulness"]["n_runs"] == 0


class _HTTPError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"secret prompt text sk-or-v1-{'x' * 20}")
        self.status_code = status_code


def test_error_detail_keeps_llm_message_and_http_status() -> None:
    try:
        try:
            raise _HTTPError(400)
        except _HTTPError as cause:
            raise LLMCallError("LLM call for Verdicts failed (BadRequestError)") from cause
    except LLMCallError as exc:
        detail = script.error_detail(exc)
    assert detail == "LLMCallError: LLM call for Verdicts failed (BadRequestError) [HTTP 400]"


def test_error_detail_other_exceptions_keep_only_the_type() -> None:
    # their text may echo prompt or passage content
    detail = script.error_detail(ValueError("passage text sk-or-v1-abcdefabcdefabcdef"))
    assert detail == "ValueError"


@pytest.mark.parametrize(("strict", "score"), [(False, 1.0), (True, 0.5)])
def test_strict_faithfulness_fails_ambiguous_claims(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, strict: bool, score: float
) -> None:
    # claim 1 supported, claim 2 ambiguous ("borderline"): passes by default, fails when strict
    llm = FakeLLM(faith_verdicts=("yes", "borderline"))
    extra = ["--metrics", "faithfulness", *(["--strict-faithfulness"] if strict else [])]
    code, out = _real_run(tmp_path, monkeypatch, llm, extra=extra)
    assert code == 0
    payload = json.loads((out / "deepeval.json").read_text())
    assert payload["strict_faithfulness"] is strict
    for run in payload["runs"]:
        assert list(run["metrics"]) == ["faithfulness"]  # --metrics: no precision case
        assert run["metrics"]["faithfulness"]["score"] == pytest.approx(score)
    assert all("contextual_precision" not in m for m, _, _ in llm.calls)
    note = script.FAITHFULNESS_STRICT_NOTE if strict else script.FAITHFULNESS_DEFAULT_NOTE
    other = script.FAITHFULNESS_DEFAULT_NOTE if strict else script.FAITHFULNESS_STRICT_NOTE
    assert note in payload["limitations"] and other not in payload["limitations"]
    md = (out / "deepeval.md").read_text()
    assert ("strict (ambiguous claims fail)" in md) is strict


def test_core_faithfulness_case_is_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = FakeLLM()
    extra = ["--metrics", "faithfulness", "--faithfulness-case", "core", "--strict-faithfulness"]
    code, out = _real_run(tmp_path, monkeypatch, llm, extra=extra)
    assert code == 0
    payload = json.loads((out / "deepeval.json").read_text())
    assert payload["faithfulness_case"] == "core"
    assert script.FAITHFULNESS_CORE_NOTE in payload["limitations"]
    assert script.FAITHFULNESS_STRICT_NOTE in payload["limitations"]
    assert "case core" in (out / "deepeval.md").read_text()
    # the grader saw the labelled cited-paper passage, not the bare judge-context node
    assert any(
        'Paper local:paper_a ("Test paper local:paper_a"), passage' in u for _, _, u in llm.calls
    )


def test_unknown_metric_is_a_setup_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _run_dir(tmp_path, monkeypatch)
    argv = ["--run-dir", str(run_dir), "--max-total", "1", "--out", str(tmp_path / "out")]
    argv += ["--benchmark", str(_bench(tmp_path)), "--metrics", "answer_relevancy", "--dry-run"]
    assert _main(argv) == 2
    assert "unknown metrics" in capsys.readouterr().err
