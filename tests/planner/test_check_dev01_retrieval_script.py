"""scripts/check_dev01_retrieval.py offline: tmp checkpoints and chunk files, no network."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import contract_factories as f
from langgraph.checkpoint.base import empty_checkpoint

from mlsec_planner.agent.planner.checkpoint import make_checkpointer
from mlsec_planner.benchmark.novelty import BenchmarkItem
from mlsec_planner.config import PROJECT_ROOT, Settings
from mlsec_planner.contracts import Passage, Verdict


def _load() -> ModuleType:
    path = PROJECT_ROOT / "scripts" / "check_dev01_retrieval.py"
    spec = importlib.util.spec_from_file_location("check_dev01_retrieval", path)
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
ADULT = f"{EXPECTED}#5:0"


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


def make_run(root: Path, name: str, *, adult_retrieved: bool, idea: str = IDEA) -> None:
    texts = {
        f"{EXPECTED}#1:0": "Gen-LRA beats DCR.",
        f"{EXPECTED}#2:0": "A likelihood ratio attack.",
        f"{EXPECTED}#3:0": "Distance to closest record baseline.",
        ADULT: "We use TVAE on the Adult dataset.",
    }
    scores = [0.9, 0.8, 0.7, 0.6]  # the Adult passage is 4th: cut at the default cap of 3
    passages = [
        f.passage(pid, EXPECTED, text, score=s)
        for (pid, text), s in zip(texts.items(), scores, strict=True)
    ]
    if not adult_retrieved:
        passages.pop()
    passages.append(f.passage(f"{NEIGHBOUR}#abstract", NEIGHBOUR, "Neighbour abstract.", score=0.5))
    papers = [f.paper(EXPECTED), f.paper(NEIGHBOUR)]
    findings = f.findings(
        papers=papers,
        passages=passages,
        queries_run=[("local_kb", "TVAE Adult membership"), ("local_kb", "gen-lra")],
    )
    lit = f.merged(papers=papers, passages=passages)
    ctx = script._context(lit, SETTINGS, cap=3, papers=30)
    write_checkpoint(
        root / f"{name}.checkpoints.sqlite",
        idea=idea,
        findings=[findings],
        plans=[f.research_plan()],
        literature=lit,
        judge_context=ctx,
    )


def write_kb(directory: Path) -> None:
    rows = [
        {"id": "2501.00001:1:0", "text": "Gen-LRA beats DCR.", "section": "Intro"},
        {"id": "2501.00001:5:0", "text": "We use TVAE on the Adult dataset.", "section": "Data"},
    ]
    (directory / "2501.00001.jsonl").write_text("\n".join(json.dumps(r) for r in rows))


def test_mentions_matches_terms_case_insensitively() -> None:
    assert script.mentions("TVAE on adult data, a Likelihood-Ratio test vs DCR") == [
        "Adult",
        "TVAE",
        "LR",
        "DCR",
    ]
    assert script.mentions("an adulthood study") == []


def test_cut_adult_passage_and_counterfactual(tmp_path: Path) -> None:
    make_run(tmp_path, "r1", adult_retrieved=True)
    rows, skipped = script.collect([tmp_path], item(), SETTINGS)
    assert skipped == [] and len(rows) == 1
    row = rows[0]
    assert row.expected_retrieved == {EXPECTED: True}
    assert row.adult_retrieved == [ADULT]
    assert row.adult_in_context == []  # retrieved but cut by the cap of 3
    assert row.stored_matches_rebuild
    assert {c: len(v) for c, v in row.counterfactual.items()} == {1: 0, 2: 0, 3: 0, 4: 1, 5: 1}
    adult_row = next(p for p in row.passages if p.passage_id == ADULT)
    assert (adult_row.passage_rank, adult_row.paper_rank, adult_row.in_context) == (4, 1, False)
    assert adult_row.terms == ["Adult", "TVAE"]


def test_not_retrieved_cannot_be_fixed_by_the_cap(tmp_path: Path) -> None:
    make_run(tmp_path, "r1", adult_retrieved=False)
    (row,) = script.collect([tmp_path], item(), SETTINGS)[0]
    assert row.adult_retrieved == []
    assert all(v == [] for v in row.counterfactual.values())


def test_other_ideas_ignored_and_wal_skipped(tmp_path: Path) -> None:
    make_run(tmp_path, "other", adult_retrieved=True, idea="Something else entirely.")
    make_run(tmp_path, "stale", adult_retrieved=True)
    (tmp_path / "stale.checkpoints.sqlite-wal").write_bytes(b"x")
    rows, skipped = script.collect([tmp_path], item(), SETTINGS)
    assert rows == []
    assert len(skipped) == 1 and "non-empty -wal" in skipped[0]


def test_scorer_changes_the_cut(tmp_path: Path) -> None:
    class Prefers:
        name = "fake"

        def score(self, queries: list[str], passages: list[Passage]) -> list[float]:
            return [1.0 if "Adult" in p.text else 0.0 for p in passages]

    make_run(tmp_path, "r1", adult_retrieved=True)
    scorer = script.CachingScorer(Prefers())
    (row,) = script.collect([tmp_path], item(), SETTINGS, scorer)[0]
    assert [len(row.counterfactual[c]) for c in (1, 2, 3)] == [1, 1, 1]
    assert next(p for p in row.passages if p.passage_id == ADULT).passage_rank == 1


def test_main_is_deterministic_and_reports_kb(tmp_path: Path) -> None:
    runs, kb = tmp_path / "runs", tmp_path / "kb"
    runs.mkdir()
    kb.mkdir()
    make_run(runs, "r1", adult_retrieved=False)
    write_kb(kb)
    bench = tmp_path / "bench.yaml"
    bench.write_text(
        "- id: dev-x\n  idea: >\n    " + IDEA + "\n  expected_verdict: already_done\n"
        "  acceptable_verdicts: [already_done]\n  expected_ids: [" + EXPECTED + "]\n"
        "  neighbor_ids: [" + NEIGHBOUR + "]\n  expected_topic: membership_inference\n"
        "  why: fixture\n"
    )
    outs = []
    for i in range(2):
        out = tmp_path / f"out{i}.md"
        argv = ["--root", str(runs), "--benchmark", str(bench), "--idea", "dev-x"]
        argv += ["--processed-dir", str(kb), "--scorer", "none", "--out", str(out)]
        assert script.main(argv) == 0
        outs.append(out.read_text())
    assert outs[0] == outs[1]
    text = outs[0]
    assert "2 chunks" in text and "Adult-mentioning chunks: 1" in text
    assert f"| {EXPECTED}#5:0 | Data | 33 | Adult, TVAE | 0 |" in text
    assert "## Counterfactual" in text and "cap 5: Adult passage of E" in text


def test_focus_only_scorer_skips_other_papers(tmp_path: Path) -> None:
    seen: list[str] = []

    class Spy:
        name = "spy"

        def score(self, queries: list[str], passages: list[Passage]) -> list[float]:
            seen.extend(p.paper_id for p in passages)
            return [1.0 if "Adult" in p.text else 0.0 for p in passages]

    make_run(tmp_path, "r1", adult_retrieved=True)
    other = "arxiv:2501.00050"
    row_scorer = script.CachingScorer(Spy(), focus_only=True)
    values = script.read_channel_values(tmp_path / "r1.checkpoints.sqlite")
    lit = values["literature"]
    extra = [f.passage(f"{other}#{i}:0", other, f"Other text {i}.", score=0.1) for i in range(5)]
    values["literature"] = lit.model_copy(
        update={
            "papers": [*lit.papers, f.paper(other)],
            "passages": [*lit.passages, *extra],
        }
    )
    row = script.analyse_run(values, item(), "r1", SETTINGS, row_scorer)
    assert other not in seen and EXPECTED in seen
    assert [len(row.counterfactual[c]) for c in (1, 2, 3)] == [1, 1, 1]
