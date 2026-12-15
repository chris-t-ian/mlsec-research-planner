"""scripts/check_context_drop.py offline: tmp checkpoints, no network, no scorer."""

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
    path = PROJECT_ROOT / "scripts" / "check_context_drop.py"
    spec = importlib.util.spec_from_file_location("check_context_drop", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


script = _load()
SETTINGS = Settings(_env_file=None).model_copy()  # type: ignore[call-arg]
IDEA = f.research_plan().idea
EXPECTED = "arxiv:2501.00001"
KB = [f"arxiv:2502.{i:05d}" for i in range(1, 4)]  # scored (local KB) papers
EXT = [f"arxiv:2503.{i:05d}" for i in range(1, 4)]  # unscored abstract-only papers, EXPECTED last


def item() -> BenchmarkItem:
    return BenchmarkItem(
        id="dev-x",
        idea=IDEA,
        expected_verdict=Verdict.ALREADY_DONE,
        acceptable_verdicts=[Verdict.ALREADY_DONE],
        expected_ids=[EXPECTED],
        neighbor_ids=[],
        expected_topic="other",
        why="fixture",
    )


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


def make_run(root: Path, name: str) -> None:
    ids = [*KB, *EXT, EXPECTED]
    passages = [
        f.passage(f"{pid}#1:0", pid, "chunk text", score=0.9 - i * 0.1) for i, pid in enumerate(KB)
    ] + [f.passage(f"{pid}#abstract", pid, "abstract text", score=None) for pid in [*EXT, EXPECTED]]
    papers = [f.paper(pid) for pid in ids]
    lit = f.merged(papers=papers, passages=passages)
    settings = SETTINGS.model_copy(
        update={"planner": SETTINGS.planner.model_copy(update={"judge_max_papers": 3})}
    )
    ctx = script._context(lit, settings, papers=3)
    write_checkpoint(
        root / f"{name}.checkpoints.sqlite",
        idea=IDEA,
        plans=[f.research_plan()],
        literature=lit,
        judge_context=ctx,
    )


def test_unscored_expected_paper_ranks_behind_all_scored(tmp_path: Path) -> None:
    make_run(tmp_path, "r1")
    settings = SETTINGS.model_copy(
        update={"planner": SETTINGS.planner.model_copy(update={"judge_max_papers": 3})}
    )
    rows, skipped = script.collect([tmp_path], item(), settings)
    assert skipped == [] and len(rows) == 1
    run = rows[0]
    assert (run.candidates, run.scored_papers, run.unscored_papers) == (7, 3, 4)
    assert run.stored_matches_rebuild
    paper = run.papers[0]
    assert (paper.in_pool, paper.scored, paper.rank, paper.in_stored_context) == (
        True,
        False,
        7,
        False,
    )
    # 3 slots: all scored papers fill them; reserving 4 unscored slots (EXPECTED is the 4th
    # unscored paper) is what would take it in
    assert paper.reserve_needed == 4
    assert paper.kept_at == {15: True, 20: True, 25: True, 30: True}


def test_render_is_deterministic_markdown(tmp_path: Path) -> None:
    make_run(tmp_path, "r1")
    rows, skipped = script.collect([tmp_path], item(), SETTINGS)
    text = script.render(rows, item(), skipped, SETTINGS, "none")
    assert text == script.render(rows, item(), skipped, SETTINGS, "none")
    assert EXPECTED in text and "| E |" in text


def test_other_idea_is_ignored(tmp_path: Path) -> None:
    make_run(tmp_path, "r1")
    other = item().model_copy(update={"idea": "A different research idea entirely."})
    rows, skipped = script.collect([tmp_path], other, SETTINGS)
    assert rows == [] and skipped == []
