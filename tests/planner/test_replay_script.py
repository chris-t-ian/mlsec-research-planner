"""scripts/replay_judge_context.py on a tiny fixture run with a fake scorer (offline)."""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import sys
from pathlib import Path
from types import ModuleType

import contract_factories as f
import pytest

from mlsec_planner.config import PROJECT_ROOT, Settings
from mlsec_planner.contracts import Passage


def _load() -> ModuleType:
    path = PROJECT_ROOT / "scripts" / "replay_judge_context.py"
    spec = importlib.util.spec_from_file_location("replay_judge_context", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    saved = dict(os.environ)  # the script sets HF offline flags at import
    try:
        spec.loader.exec_module(mod)
    finally:
        os.environ.clear()
        os.environ.update(saved)
    return mod


script = _load()

BENCH = """
- id: dev-99
  idea: >
    Does a toy idea work?
  expected_verdict: already_done
  acceptable_verdicts: [already_done]
  expected_ids: [arxiv:2501.00001]
  neighbor_ids: [arxiv:2501.00002, arxiv:2501.00003]
  expected_topic: membership_inference
  why: test
"""


class FakeScorer:
    name = "fake"

    def __init__(self) -> None:
        self.n = 0

    def score(self, queries: list[str], passages: list[Passage]) -> list[float]:
        self.n += len(passages)
        # relevance only by the marker in the text
        return [1.0 if "relevant" in p.text else 0.0 for p in passages]


def _settings(n: int = 1) -> Settings:
    cfg = Settings().planner.model_copy(update={"judge_max_papers": n})
    return Settings().model_copy(update={"planner": cfg})


def _run_json(idea: str = "Does a toy idea work?") -> dict:
    papers = [f.paper(f"arxiv:2501.0000{i}") for i in (1, 2, 3)] + [f.paper("arxiv:2501.00009")]
    passages = [
        # source scores prefer 2501.00002 and 00003; the scorer prefers 00001
        f.passage("arxiv:2501.00001#0", "arxiv:2501.00001", "relevant text " * 3, score=0.1),
        f.passage("arxiv:2501.00002#0", "arxiv:2501.00002", "other text " * 3, score=0.9),
        f.passage("arxiv:2501.00003#0", "arxiv:2501.00003", "other more " * 3, score=0.8),
    ]
    plan = f.research_plan()
    return {
        "idea": idea,
        "plans": [plan.model_dump(mode="json")],
        "literature": f.merged(papers=papers, passages=passages).model_dump(mode="json"),
    }


@pytest.fixture
def runs(tmp_path: Path) -> tuple[Path, Path]:
    d = tmp_path / "runs"
    d.mkdir()
    (d / "a.json").write_text(json.dumps(_run_json()), encoding="utf-8")
    (d / "b_failed.json").write_text(
        json.dumps({"idea": "Does a toy idea work?", "plans": [], "literature": None}),
        encoding="utf-8",
    )
    bench = tmp_path / "dev.yaml"
    bench.write_text(BENCH, encoding="utf-8")
    return d, bench


def test_replay_both_modes_and_skip(runs: tuple[Path, Path]) -> None:
    d, bench = runs
    text = script.run(d, bench, _settings(1), FakeScorer())
    assert "## a.json (dev-99)" in text
    assert "| expected | arxiv:2501.00001 | 3 (retrieved, outside top 1) | 1 |" in text
    assert "| neighbor | arxiv:2501.00002 | 1 | 2 (retrieved, outside top 1) |" in text
    assert "retrieved, no passage" not in text
    assert "entering with rerank: arxiv:2501.00001; leaving: arxiv:2501.00002" in text
    assert "## b_failed.json (dev-99)" in text
    assert "Skipped: no literature in the run" in text


def test_not_retrieved_label(runs: tuple[Path, Path]) -> None:
    d, bench = runs
    bench.write_text(BENCH.replace("2501.00003", "2501.77777"), encoding="utf-8")
    text = script.run(d, bench, _settings(1), FakeScorer())
    assert "| neighbor | arxiv:2501.77777 | not retrieved | not retrieved |" in text


def test_unknown_idea_still_replays(runs: tuple[Path, Path]) -> None:
    d, bench = runs
    (d / "a.json").write_text(json.dumps(_run_json("Something else")), encoding="utf-8")
    text = script.run(d, bench, _settings(1), FakeScorer())
    assert "## a.json (idea not in benchmark)" in text


def test_scorer_is_not_called_twice_per_passage(runs: tuple[Path, Path]) -> None:
    d, bench = runs
    scorer = FakeScorer()
    script.replay_run(d / "a.json", script.load_benchmark(bench), _settings(1), scorer)
    # score mode: no paper has more passages than the cap -> 0; rerank mode: 3 passages once
    assert scorer.n == 3


def test_network_guard_blocks_and_restores() -> None:
    restore = script.block_network()
    try:
        s = socket.socket()
        with pytest.raises(script.NetworkBlockedError):
            s.connect(("127.0.0.1", 9))
        s.close()
    finally:
        restore()
    s = socket.socket()
    s.close()
    assert socket.socket.connect is not None
    assert socket.socket.connect.__name__ == "connect"


def test_script_sets_hf_offline_flags_before_other_imports() -> None:
    text = (PROJECT_ROOT / "scripts" / "replay_judge_context.py").read_text(encoding="utf-8")
    head = text.split("import argparse", 1)[0]
    assert 'os.environ["HF_HUB_OFFLINE"] = "1"' in head
    assert 'os.environ["TRANSFORMERS_OFFLINE"] = "1"' in head
    assert "_env_file=None" in text  # .env is never read


def _main_env(monkeypatch: pytest.MonkeyPatch, runs: tuple[Path, Path]) -> list[str]:
    from mlsec_planner.agent.planner import wiring

    d, bench = runs
    (d / "c.json").write_text(json.dumps(_run_json()), encoding="utf-8")
    monkeypatch.setattr(wiring, "passage_scorer", lambda settings, retrieval: FakeScorer())
    return ["--runs-dir", str(d), "--benchmark", str(bench)]


def test_main_stdout_markdown_and_stderr_progress(
    runs: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _main_env(monkeypatch, runs)
    assert script.main(args) == 0
    cap = capsys.readouterr()
    assert cap.out.startswith("# Judge paper ranking replay")
    assert "Skipped: no literature in the run" in cap.out  # b_failed.json
    assert "replaying a.json" in cap.err and "replaying" not in cap.out


def test_main_only_and_out_file(
    runs: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    args = _main_env(monkeypatch, runs)
    out = tmp_path / "report.md"
    assert script.main([*args, "--only", "c.json", "--out", str(out)]) == 0
    cap = capsys.readouterr()
    assert cap.out == ""  # Markdown goes to --out only
    assert "replaying c.json" in cap.err and "a.json" not in cap.err
    text = out.read_text(encoding="utf-8")
    assert "## c.json (dev-99)" in text and "a.json" not in text and "b_failed" not in text
