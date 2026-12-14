"""scripts/check_saturation.py offline: tmp checkpoints written by the test, no network."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import contract_factories as f
from langgraph.checkpoint.base import empty_checkpoint

from mlsec_planner.agent.planner.checkpoint import make_checkpointer
from mlsec_planner.benchmark.novelty import BenchmarkItem
from mlsec_planner.config import PROJECT_ROOT, Settings
from mlsec_planner.contracts import Verdict


def _load() -> ModuleType:
    path = PROJECT_ROOT / "scripts" / "check_saturation.py"
    spec = importlib.util.spec_from_file_location("check_saturation", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


script = _load()
SETTINGS = Settings(_env_file=None)  # type: ignore[call-arg]
IDEA = f.research_plan().idea
EXPECTED = "arxiv:2501.00001"
NEIGHBOUR = "arxiv:2501.00099"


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


def round_findings(rnd: int, ids: list[str], scores: list[float]) -> Any:
    return f.findings(
        round=rnd,
        papers=[f.paper(i) for i in ids],
        passages=[
            f.passage(f"{i}#abstract", i, f"Abstract of {i}.", score=s)
            for i, s in zip(ids, scores, strict=True)
        ],
    )


def item() -> BenchmarkItem:
    return BenchmarkItem(
        id="dev-x",
        idea=IDEA,
        expected_verdict=Verdict.ALREADY_DONE,
        acceptable_verdicts=[Verdict.ALREADY_DONE],
        expected_ids=[EXPECTED],
        neighbor_ids=[NEIGHBOUR],
        expected_topic="membership_inference",
        why="fixture",
    )


def make_runs(root: Path) -> None:
    ids1 = [EXPECTED, "arxiv:2501.00002", "arxiv:2501.00003", "arxiv:2501.00004"]
    ids2 = ["arxiv:2501.00005", NEIGHBOUR]  # 2 new papers; the neighbour scores lowest
    findings = [
        round_findings(0, ids1, [0.9, 0.8, 0.7, 0.6]),
        round_findings(1, [*ids2, ids1[1]], [0.85, 0.1, 0.8]),
        round_findings(2, ["arxiv:2501.00006"], [0.95]),
    ]
    write_checkpoint(
        root / "run1.checkpoints.sqlite",
        idea=IDEA,
        plans=[f.research_plan()],
        findings=findings,
    )
    write_checkpoint(root / "other.checkpoints.sqlite", idea="not a dev idea", findings=findings)
    write_checkpoint(root / "empty.checkpoints.sqlite", idea=IDEA, plans=[f.research_plan()])


def small_settings(top: int) -> Settings:
    cfg = SETTINGS.planner.model_copy(update={"judge_max_papers": top})
    return SETTINGS.model_copy(update={"planner": cfg})


def test_rows_follow_the_merge_logic_and_the_score_ranking(tmp_path: Path) -> None:
    make_runs(tmp_path)
    results, skipped = script.collect([tmp_path], [item()], small_settings(3))
    assert [r.label.split("/")[-1] for r in results] == ["run1"]
    assert sorted(s.split(":")[0].split("/")[-1] for s in skipped) == ["empty", "other"]
    rows = results[0].rows
    assert [(r.round, r.pool, r.new_today, r.new_top) for r in rows] == [
        (1, 4, 4, 3),  # top 3 of round 1
        (2, 6, 2, 1),  # 00005 (0.85) enters the top 3; the neighbour does not
        (3, 7, 1, 1),  # 00006 (0.95) enters
    ]
    assert rows[0].ranks[EXPECTED] == 1 and rows[0].ranks[NEIGHBOUR] is None
    assert rows[1].ranks[NEIGHBOUR] == 6 and rows[2].ranks[EXPECTED] == 2
    assert rows[2].top_ids == frozenset({EXPECTED})


def test_stop_round_today_and_alternative(tmp_path: Path) -> None:
    make_runs(tmp_path)
    rows = script.collect([tmp_path], [item()], small_settings(3))[0][0].rows
    today = script.stop_round(rows, alt=None, today_min=3, max_rounds=3)
    assert today == (2, "saturated")  # 2 new papers in round 2
    assert script.stop_round(rows, alt=1, today_min=3, max_rounds=3) == (3, "max_rounds")
    assert script.stop_round(rows, alt=2, today_min=3, max_rounds=3) == (2, "saturated")


def test_output_is_deterministic_and_checkpoints_stay_untouched(tmp_path: Path) -> None:
    make_runs(tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    out1, out2 = tmp_path.parent / "o1.md", tmp_path.parent / "o2.md"
    args = ["--root", str(tmp_path), "--benchmark"]
    bench = tmp_path.parent / "bench.yaml"
    bench.write_text(
        "- id: dev-x\n  idea: " + repr(IDEA) + "\n  expected_verdict: already_done\n"
        "  acceptable_verdicts: [already_done]\n  expected_ids: [" + EXPECTED + "]\n"
        "  neighbor_ids: [" + NEIGHBOUR + "]\n  expected_topic: membership_inference\n"
        "  why: fixture\n",
        encoding="utf-8",
    )
    assert script.main([*args, str(bench), "--out", str(out1)]) == 0
    assert script.main([*args, str(bench), "--out", str(out2)]) == 0
    assert out1.read_bytes() == out2.read_bytes()
    text = out1.read_text(encoding="utf-8")
    assert "## dev-x" in text and "## Summary" in text and "top-30 new >= 3" in text
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def row(rnd: int, new_today: int, new_top: int, top: set[str], pivot: int = 0) -> Any:
    return script.RoundRow(
        pivot=pivot,
        round=rnd,
        pool=10 * rnd,
        new_today=new_today,
        new_top=new_top,
        ranks={},
        top_ids=frozenset(top),
    )


def test_todays_rule_stops_at_max_rounds_or_when_the_run_ended() -> None:
    rows = [row(1, 9, 5, set()), row(2, 9, 3, set()), row(3, 9, 1, set())]
    assert script.stop_round(rows, alt=None, today_min=3, max_rounds=3) == (3, "max_rounds")
    assert script.stop_round(rows[:1], alt=None, today_min=3, max_rounds=3) == (
        1,
        "run ended (not by this rule)",
    )


def run_of(label: str, rows: list[Any]) -> Any:
    res = script.RunResult(label=label, idea_id="dev-x")
    res.rows = rows
    return res


def test_summary_counts_lost_gained_saved_and_excludes_short_pivots() -> None:
    lost_run = run_of(  # E enters the top only in round 3; alternative t=1 stops after round 2
        "d/lost",
        [row(1, 9, 5, set()), row(2, 9, 0, set()), row(3, 9, 4, {EXPECTED})],
    )
    gained_run = run_of(  # E leaves the top in round 3 (pushed out); t=1 stops after round 2
        "d/gained",
        [row(1, 9, 5, {NEIGHBOUR}), row(2, 9, 0, {NEIGHBOUR}), row(3, 9, 4, set())],
    )
    short_run = run_of("d/short", [row(1, 9, 5, set())])  # ended after round 1, rule says go on
    lines = script.summarize([lost_run, gained_run, short_run], SETTINGS)
    text = "\n".join(lines)
    assert "Comparable pivots: 2 of 3 (excluded: 1" in text
    assert "- d/short pivot 0: 1 round(s)" in text
    assert "| today (all new >= 3) | 6 | 0 | 0 | 0 | 0 |" in text
    assert "| top-30 new >= 1 | 4 | 2 | 2 | 1 | 1 |" in text
    assert "| top-30 new >= 2 | 4 | 2 | 2 | 1 | 1 |" in text
    assert "| top-30 new >= 5 | 4 | 2 | 2 | 1 | 1 |" in text  # round 2 has 0 new in all cases
    assert f"- t=1, d/lost pivot 0: lost {EXPECTED} (stop round 2 instead of 3)" in text
    assert f"- t=1, d/gained pivot 0: gained {NEIGHBOUR} (stop round 2 instead of 3)" in text


def test_a_nonempty_wal_file_is_skipped_with_a_warning(tmp_path: Path) -> None:
    make_runs(tmp_path)
    (tmp_path / "run1.checkpoints.sqlite-wal").write_bytes(b"x")
    results, skipped = script.collect([tmp_path], [item()], small_settings(3))
    assert results == []
    assert any("run1" in s and "WARNING: non-empty -wal" in s for s in skipped)
    (tmp_path / "run1.checkpoints.sqlite-wal").write_bytes(b"")  # empty wal is fine
    assert len(script.collect([tmp_path], [item()], small_settings(3))[0]) == 1
