"""scripts/replay_judge.py offline: tmp checkpoint written by the test, fake judge LLM."""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import contract_factories as f
import planner_fakes as pf
import pytest
from langgraph.checkpoint.base import empty_checkpoint

from mlsec_planner.agent.planner.checkpoint import make_checkpointer
from mlsec_planner.agent.planner.llm_client import LLMClientDeps
from mlsec_planner.config import PROJECT_ROOT, ConfigError, Settings
from mlsec_planner.contracts import NoveltyOut, RunStatus


def _load() -> ModuleType:
    path = PROJECT_ROOT / "scripts" / "replay_judge.py"
    spec = importlib.util.spec_from_file_location("replay_judge", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


script = _load()
SETTINGS = Settings(_env_file=None)  # type: ignore[call-arg]
PRICED = next(iter(SETTINGS.models.prices))
BAD_QUOTE = "a sentence that appears in none of the passages at all"
OVERRIDE = "OVERRIDE-JUDGE-PROMPT-TEXT"


def write_checkpoint(path: Path, **values: Any) -> None:
    saver = make_checkpointer(path)
    cp = empty_checkpoint()
    cp["channel_values"] = values
    saver.put(
        {"configurable": {"thread_id": "t", "checkpoint_ns": ""}},
        cp,
        {"source": "loop", "step": 1, "parents": {}},  # type: ignore[arg-type]
        {},
    )
    saver.conn.close()


def full_values(idea: str = "Does Gen-LRA work against TVAE trained on Adult?") -> dict[str, Any]:
    return {
        "run_id": "r",
        "idea": idea,
        "plans": [f.research_plan()],
        "literature": f.merged(),
        "judge_context": f.judge_context(),
        "llm_calls": [],
        "status": RunStatus.RUNNING,
    }


def judgement(quote: str = f.QUOTE_A, **over: Any) -> NoveltyOut:
    cw = f.closest_work_data(quotes=[{"passage_id": f.PASSAGE_A, "quote": quote}])
    return f.novelty_out(**({"closest_work": [cw]} | over))


def ctx_at(tmp_path: Path, name: str = "a", **over: Any) -> Any:
    path = tmp_path / f"{name}.checkpoints.sqlite"
    write_checkpoint(path, **(full_values() | over))
    loaded = script.load_context(path, [])
    assert isinstance(loaded, script.LoadedContext)
    return loaded


def prompt_file(tmp_path: Path, text: str = OVERRIDE) -> Path:
    p = tmp_path / "judge_v2.md"
    p.write_text(text, encoding="utf-8")
    return p


def config(tmp_path: Path) -> Any:
    return script.parse_config(f"{prompt_file(tmp_path)}:{PRICED}", SETTINGS)


def run(
    contexts: list[Any],
    configs: list[Any],
    steps: list[Any],
    *,
    max_total: float = 5.0,
    chats: list[Any] | None = None,
) -> Any:
    def factory(settings: Settings, model: str) -> LLMClientDeps:
        deps, chat = pf.llm_deps(steps)
        if chats is not None:
            chats.append(chat)
        return deps

    return script.run_replay(
        contexts,
        [],
        configs,
        SETTINGS,
        max_total=max_total,
        llm_factory=factory,
        base_prompts=pf.PROMPTS.directory,
    )


def test_checkpoint_opened_read_only(tmp_path: Path) -> None:
    ctx = ctx_at(tmp_path)
    path = ctx.path
    listing = sorted(p.name for p in tmp_path.iterdir())
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    hash_before = hashlib.sha256(before[0]).hexdigest()
    again = script.load_context(path, [])
    assert isinstance(again, script.LoadedContext)
    assert again.state["judge_context"] == f.judge_context()
    assert (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns) == (
        hash_before,
        before[1],
    )
    assert sorted(p.name for p in tmp_path.iterdir()) == listing  # no new wal / shm files


def test_context_without_plan_or_judge_context_is_skipped(tmp_path: Path) -> None:
    for name, drop in (("p", "plans"), ("j", "judge_context")):
        path = tmp_path / f"{name}.sqlite"
        write_checkpoint(path, **{k: v for k, v in full_values().items() if k != drop})
        out = script.load_context(path, [])
        assert isinstance(out, script.SkippedContext)
        assert drop.split("_")[0].rstrip("s") in out.reason
    missing = script.load_context(tmp_path / "nope.sqlite", [])
    assert isinstance(missing, script.SkippedContext)


def test_prompt_override_is_used(tmp_path: Path) -> None:
    chats: list[Any] = []
    report = run(
        [ctx_at(tmp_path)], [config(tmp_path)], [pf.structured_reply(judgement())], chats=chats
    )
    assert report.rows[0].status == "ok"
    sent = " ".join(str(m.content) for m in chats[0].requests[0])
    assert OVERRIDE in sent


def test_invalid_override_prompt_is_a_setup_error(tmp_path: Path) -> None:
    missing = tmp_path / "missing.md"
    with pytest.raises(script.ReplaySetupError):
        script.parse_config(f"{missing}:{PRICED}", SETTINGS)
    with pytest.raises(ConfigError):
        script.parse_config(f"{prompt_file(tmp_path)}:not/a-priced-model", SETTINGS)


def test_cap_stops_before_a_call_that_does_not_fit(tmp_path: Path) -> None:
    ctxs = [ctx_at(tmp_path, "a"), ctx_at(tmp_path, "b")]
    chats: list[Any] = []
    # priced at 1 / 4 USD per 1M: set the cap just under the worst case of one call
    report = run(
        ctxs, [config(tmp_path)], [pf.structured_reply(judgement())], max_total=1e-9, chats=chats
    )
    assert report.rows == []
    assert report.stop_reason.startswith("cap")
    assert all(not c.requests for c in chats)


def test_cap_stops_after_first_call_when_second_does_not_fit(tmp_path: Path) -> None:
    ctxs = [ctx_at(tmp_path, "a"), ctx_at(tmp_path, "b")]
    probe = run(ctxs[:1], [config(tmp_path)], [pf.structured_reply(judgement())])
    one = probe.rows[0].cost_usd
    assert one > 0
    llm, _ = pf.llm_deps([])
    worst = script.estimate_call(ctxs[0], llm, pf.PROMPTS, SETTINGS)
    report = run(
        ctxs,
        [config(tmp_path)],
        [pf.structured_reply(judgement()), pf.structured_reply(judgement())],
        max_total=one + worst * 0.99,
    )
    assert len(report.rows) == 1
    assert "cap" in report.stop_reason
    assert report.spent_usd == pytest.approx(one)


def test_failed_call_becomes_a_row(tmp_path: Path) -> None:
    ctxs = [ctx_at(tmp_path, "a"), ctx_at(tmp_path, "b")]
    ref_bad = pf.structured_reply(f.novelty_out())
    ref_bad.tool_calls[0]["args"] = {**ref_bad.tool_calls[0]["args"], "closest_work": []}
    steps = [ref_bad, ref_bad, pf.structured_reply(judgement())]
    report = run(ctxs, [config(tmp_path)], steps)
    assert [r.status for r in report.rows] == ["failed", "ok"]
    assert report.rows[0].verdict is None
    assert report.rows[0].cost_usd > 0


def test_row_fields_quotes_retries_and_acceptable(tmp_path: Path) -> None:
    ctx = ctx_at(tmp_path)
    ctx.acceptable = ["partially_done"]
    ctx.idea_id = "dev-03"
    steps = [pf.structured_reply(judgement(BAD_QUOTE)), pf.structured_reply(judgement(BAD_QUOTE))]
    report = run([ctx], [config(tmp_path)], steps)
    row = report.rows[0]
    assert (row.verdict, row.acceptable, row.judge_retries) == ("partially_done", "yes", 1)
    assert (row.quotes_verified, row.quotes_failed) == (0, 1)
    assert row.failed_quote_reasons == [f"{f.PASSAGE_A}: quote not found verbatim in the passage"]
    md = script.render_markdown(report)
    assert "dev-03 verdicts: partially_done" in md and "stop reason: done" in md


def test_uncovered_dimension_extraction() -> None:
    text = "The attack exists. Uncovered dimension: no TVAE evaluation. Other sentence."
    assert script.uncovered_dimension(text) == "Uncovered dimension: no TVAE evaluation."
    assert script.uncovered_dimension("Uncovered dimension: at line end\nNext") == (
        "Uncovered dimension: at line end"
    )
    assert script.uncovered_dimension("Nothing here. Not an Uncovered dimension: x") == "(missing)"
    assert script.uncovered_dimension("") == "(missing)"


def test_uncovered_dimension_in_row(tmp_path: Path) -> None:
    j = judgement(reasoning="Overlap. Uncovered dimension: TVAE on Adult. Done.")
    report = run([ctx_at(tmp_path)], [config(tmp_path)], [pf.structured_reply(j)])
    assert report.rows[0].uncovered == "Uncovered dimension: TVAE on Adult."


def test_dry_run_makes_no_call_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = ctx_at(tmp_path)
    chats: list[Any] = []

    def factory(settings: Settings, model: str) -> LLMClientDeps:
        deps, chat = pf.llm_deps([])
        chats.append(chat)
        return deps

    lines = script.dry_run_lines(
        [ctx],
        [],
        [config(tmp_path)],
        SETTINGS,
        max_total=1.0,
        llm_factory=factory,
        base_prompts=pf.PROMPTS.directory,
    )
    text = "\n".join(lines)
    assert "worst case" in text and ctx.path.name in text and "not in benchmark" in text
    assert chats and all(not c.requests for c in chats)  # estimated, never called


def test_invalid_second_config_fails_before_any_call(tmp_path: Path) -> None:
    good = config(tmp_path)
    calls: list[str] = []

    def factory(settings: Settings, model: str) -> LLMClientDeps:
        calls.append(model)
        if len(calls) == 2:
            raise script.ReplaySetupError("client for config 2 cannot be built")
        deps, _chat = pf.llm_deps([pf.structured_reply(judgement())])
        return deps

    with pytest.raises(script.ReplaySetupError, match="config 2"):
        script.run_replay(
            [ctx_at(tmp_path)],
            [],
            [good, good],
            SETTINGS,
            max_total=5.0,
            llm_factory=factory,
            base_prompts=pf.PROMPTS.directory,
        )
    assert calls == [PRICED, PRICED]  # both clients built first; no judge call was possible


def test_invalid_prompt_in_second_config_is_a_setup_error(tmp_path: Path) -> None:
    good = config(tmp_path)
    broken = tmp_path / "base_missing"
    broken.mkdir()
    (broken / "judge.md").write_text("x", encoding="utf-8")  # other prompts missing
    with pytest.raises(script.ReplaySetupError):
        script.prepare(
            [good],
            SETTINGS,
            lambda s, m: pf.llm_deps([])[0],
            tmp_path,
            broken,
        )


@pytest.fixture
def patched_main(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(script, "get_settings", lambda: SETTINGS)
    monkeypatch.setattr(script, "configure_logging", lambda *_: None)
    monkeypatch.setattr(script, "PROMPTS_DIR", pf.PROMPTS.directory)  # never the shipped prompts


def test_main_dry_run_prints_plan_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], patched_main: None
) -> None:
    ctx = ctx_at(tmp_path)
    judge_md = tmp_path / "copy_judge.md"
    judge_md.write_text((pf.PROMPTS.directory / "judge.md").read_text(encoding="utf-8"))
    out = tmp_path / "report.md"
    before = sorted(p.name for p in tmp_path.iterdir())
    rc = script.main(
        [
            "--context", str(ctx.path),
            "--config", f"{judge_md}:{PRICED}",
            "--max-total", "1",
            "--dry-run",
            "--out", str(out),
        ]
    )  # fmt: skip
    text = capsys.readouterr().out
    assert rc == 0 and "dry run" in text and "worst case" in text and ctx.path.name in text
    assert sorted(p.name for p in tmp_path.iterdir()) == before
    assert not out.exists() and not out.with_suffix(".json").exists()


def test_main_rejects_non_positive_cap(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], patched_main: None
) -> None:
    ctx = ctx_at(tmp_path)
    cfg = f"{prompt_file(tmp_path)}:{PRICED}"
    rc = script.main(["--context", str(ctx.path), "--config", cfg, "--max-total", "0"])
    assert rc == 2 and "max-total" in capsys.readouterr().err


# ------------------------------------------- v1.0.5 field, conflict column, --repeats

CONFLICT = {"uncovered_dimension": "none"}  # partially_done + none


def test_row_reads_the_contract_field_and_the_report_shows_it(tmp_path: Path) -> None:
    j = judgement(uncovered_dimension="threat_model")
    report = run([ctx_at(tmp_path)], [config(tmp_path)], [pf.structured_reply(j)])
    row = report.rows[0]
    assert (row.dimension, row.conflict, row.repeat) == ("threat_model", None, 1)
    md = script.render_markdown(report)
    assert "| conflict after retry |" in md and "| threat_model | no |" in md


def test_surviving_conflict_is_recorded_and_counted(tmp_path: Path) -> None:
    j = judgement(**CONFLICT)
    report = run(
        [ctx_at(tmp_path)],
        [config(tmp_path)],
        [pf.structured_reply(j), pf.structured_reply(j)],  # first answer and its one retry
    )
    row = report.rows[0]
    assert row.conflict and "partially_done" in row.conflict
    md = script.render_markdown(report)
    assert "| yes |" in md and "conflicts after retry 1/1" in md


def test_old_records_fall_back_to_the_reasoning_sentence(tmp_path: Path) -> None:
    class Old:  # a pre-1.0.5 judgement: no uncovered_dimension, no dimension_conflict()
        pass

    assert script.dimension_of(Old()) is None
    assert script.dimension_of({"verdict": "partially_done"}) is None  # dict from an old record
    assert script.dimension_of({"uncovered_dimension": "target"}) == "target"
    assert script.conflict_of(Old()) is None
    row = script.Row(config="c", context="x", idea_id=None, uncovered="Uncovered dimension: X.")
    assert script.shown_dimension(row) == "Uncovered dimension: X."
    assert script.shown_dimension(row.model_copy(update={"dimension": "target"})) == "target"


def test_checkpoint_with_a_pre_1_0_5_assessment_still_loads(tmp_path: Path) -> None:
    old = f.assessment().model_dump(mode="python")
    del old["judgement"]["uncovered_dimension"]
    path = tmp_path / "old.checkpoints.sqlite"
    write_checkpoint(path, **full_values(), assessment=old)
    loaded = script.load_context(path, [])
    assert isinstance(loaded, script.LoadedContext)


def test_repeats_run_each_context_n_times_and_summarise_over_all(tmp_path: Path) -> None:
    ok = pf.structured_reply(judgement(uncovered_dimension="none", verdict="already_done"))
    steps = [ok, ok, ok]
    chats: list[Any] = []
    report = run([ctx_at(tmp_path)], [config(tmp_path)], steps, chats=chats)  # repeats default
    assert [r.repeat for r in report.rows] == [1]

    def factory(settings: Settings, model: str) -> LLMClientDeps:
        deps, _ = pf.llm_deps(steps)
        return deps

    report = script.run_replay(
        [ctx_at(tmp_path, "b", idea="dev-01 idea")],
        [],
        [config(tmp_path)],
        SETTINGS,
        max_total=5.0,
        llm_factory=factory,
        base_prompts=pf.PROMPTS.directory,
        repeats=3,
    )
    assert [r.repeat for r in report.rows] == [1, 2, 3]
    assert [r.status for r in report.rows] == ["ok"] * 3


def test_repeats_cap_is_checked_before_every_call(tmp_path: Path) -> None:
    ok = pf.structured_reply(judgement())

    def factory(settings: Settings, model: str) -> LLMClientDeps:
        deps, _ = pf.llm_deps([ok, ok, ok])
        return deps

    ctx = ctx_at(tmp_path)
    prompts = script.make_prompts(config(tmp_path), tmp_path, pf.PROMPTS.directory)
    worst = script.estimate_call(ctx, factory(SETTINGS, PRICED), prompts, SETTINGS)
    report = script.run_replay(
        [ctx],
        [],
        [config(tmp_path)],
        SETTINGS,
        max_total=worst * 0.5,  # the worst case of even the first call does not fit
        llm_factory=factory,
        base_prompts=pf.PROMPTS.directory,
        repeats=3,
    )
    assert report.rows == [] and report.stop_reason.startswith("cap:")


def test_repeats_flag_is_validated_and_scales_the_dry_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = script.build_parser().parse_args(
        ["--context", "c", "--config", "p.md:m", "--max-total", "1", "--repeats", "4"]
    )
    assert args.repeats == 4
    assert (
        script.build_parser()
        .parse_args(["--context", "c", "--config", "p.md:m", "--max-total", "1"])
        .repeats
        == 1
    )
    assert (
        script.main(["--context", "c", "--config", "p.md:m", "--max-total", "1", "--repeats", "0"])
        == 2
    )


def test_dry_run_multiplies_calls_and_worst_case_by_repeats(tmp_path: Path) -> None:
    def lines(repeats: int) -> list[str]:
        def factory(settings: Settings, model: str) -> LLMClientDeps:
            return pf.llm_deps([])[0]

        return script.dry_run_lines(
            [ctx_at(tmp_path)],
            [],
            [config(tmp_path)],
            SETTINGS,
            max_total=1.0,
            llm_factory=factory,
            base_prompts=pf.PROMPTS.directory,
            repeats=repeats,
        )

    def totals(text: list[str]) -> tuple[int, float]:
        last = text[-1]
        n = int(last.split("calls planned: ")[1].split(" ")[0])
        usd = float(last.split("worst case total $")[1].split(";")[0])
        return n, usd

    (n1, usd1), (n3, usd3) = totals(lines(1)), totals(lines(3))
    assert (n1, n3) == (1, 3)
    assert usd3 == pytest.approx(3 * usd1, abs=2e-4)  # totals print with 4 decimals
    assert "(3 repeat(s))" in lines(3)[-1]
