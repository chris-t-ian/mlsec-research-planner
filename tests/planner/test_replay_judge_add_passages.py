"""scripts/replay_judge.py --add-passages offline: processed files and checkpoints written by
the test, fake judge LLM, fixture prompts. Never reads data/ or benchmarks/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import contract_factories as f
import planner_fakes as pf
import pytest
import test_replay_judge_script as base
import yaml

from mlsec_planner.benchmark.novelty import BenchmarkItem
from mlsec_planner.contracts import Verdict

script = base.script
PAPER = "2508.21146"
TARGET = f"arxiv:{PAPER}#36:0"
TEXT_36 = "Table 2 lists the datasets: Adult, Census and Credit are used in all experiments."
TEXT_5 = "Related Works. Another paper studies shadow models on images."


def item(idea_id: str = "dev-01") -> BenchmarkItem:
    return BenchmarkItem(
        id=idea_id,
        idea="idea text",
        expected_verdict=Verdict.ALREADY_DONE,
        acceptable_verdicts=[Verdict.ALREADY_DONE],
        expected_ids=[],
        neighbor_ids=[],
        expected_topic="membership_inference",
        why="x",
    )


ITEMS = [item("dev-01"), item("dev-03")]


def processed(tmp_path: Path, paper: str = PAPER, texts: dict[str, str] | None = None) -> Path:
    d = tmp_path / "processed"
    d.mkdir(exist_ok=True)
    texts = texts or {f"{paper}:36:0": TEXT_36, f"{paper}:5:0": TEXT_5}
    rows = [
        {
            "id": cid,
            "arxiv_id": paper,
            "title": "Local Likelihood Attacks",
            "authors": ["J. Ward"],
            "year": 2025,
            "section": f"Section {cid.split(':')[1]}",
            "text": text,
        }
        for cid, text in texts.items()
    ]
    (d / f"{paper}.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    return d


def spec_file(tmp_path: Path, entries: list[dict[str, Any]]) -> Path:
    p = tmp_path / "add.yaml"
    p.write_text(yaml.safe_dump(entries), encoding="utf-8")
    return p


def entry(**over: Any) -> dict[str, Any]:
    return {
        "idea": "dev-01",
        "paper": f"arxiv:{PAPER}",
        "chunks": [f"{PAPER}:36:0", f"{PAPER}:5:0"],
    } | over


def load(tmp_path: Path, entries: list[dict[str, Any]]) -> Any:
    return script.load_add_passages(spec_file(tmp_path, entries), ITEMS, processed(tmp_path))


def dev01(tmp_path: Path, name: str = "a") -> Any:
    ctx = base.ctx_at(tmp_path, name)
    ctx.idea_id = "dev-01"
    return ctx


# --------------------------------------------------------------------------- loader


def test_loader_rejects_an_unknown_key(tmp_path: Path) -> None:
    with pytest.raises(script.ReplaySetupError, match="entry 1"):
        load(tmp_path, [entry(extra="x")])


def test_loader_rejects_a_missing_chunk_id(tmp_path: Path) -> None:
    with pytest.raises(script.ReplaySetupError, match=f"{PAPER}:99:0 not in"):
        load(tmp_path, [entry(chunks=[f"{PAPER}:99:0"])])


def test_loader_rejects_an_unknown_idea_and_a_missing_paper_file(tmp_path: Path) -> None:
    with pytest.raises(script.ReplaySetupError, match="dev-77"):
        load(tmp_path, [entry(idea="dev-77")])
    with pytest.raises(script.ReplaySetupError, match="no processed file"):
        load(tmp_path, [entry(paper="arxiv:1111.11111")])


def test_loader_rejects_text_over_the_contract_maximum(tmp_path: Path) -> None:
    d = processed(tmp_path, texts={f"{PAPER}:36:0": "x" * 4001})
    p = spec_file(tmp_path, [entry(chunks=[f"{PAPER}:36:0"])])
    with pytest.raises(script.ReplaySetupError, match="4001 characters"):
        script.load_add_passages(p, ITEMS, d)


# --------------------------------------------------------------------------- context


def test_passages_are_appended_verbatim_with_section_and_local_kb_id(tmp_path: Path) -> None:
    ctx = dev01(tmp_path)
    before = list(ctx.state["judge_context"].passages)
    out = script.add_passages(ctx, load(tmp_path, [entry()]))
    jc = out.state["judge_context"]
    assert jc.passages[: len(before)] == before  # after the existing ones
    new = jc.passages[len(before) :]
    assert [p.passage_id for p in new] == [TARGET, f"arxiv:{PAPER}#5:0"]
    assert new[0].text == TEXT_36 and new[0].section == "Section 36"
    assert (new[0].kind, new[0].source.value, new[0].score) == ("chunk", "local_kb", None)
    assert out.added_ids == [p.passage_id for p in new]
    assert out.paper_counts == {f"arxiv:{PAPER}": 2}
    # the input context is untouched (in memory only, a copy)
    assert len(ctx.state["judge_context"].passages) == len(before)


def test_a_duplicate_is_skipped_and_reported(tmp_path: Path) -> None:
    added = load(tmp_path, [entry()])
    once = script.add_passages(dev01(tmp_path), added)
    twice = script.add_passages(once, added)
    assert twice.added_ids == [] and twice.present_ids == [TARGET, f"arxiv:{PAPER}#5:0"]
    assert len(twice.state["judge_context"].passages) == len(once.state["judge_context"].passages)


def test_a_paper_missing_from_the_context_gets_a_paper_ref(tmp_path: Path) -> None:
    out = script.add_passages(dev01(tmp_path), load(tmp_path, [entry()]))
    paper = next(p for p in out.state["judge_context"].papers if p.paper_id == f"arxiv:{PAPER}")
    assert (paper.title, paper.year, paper.authors) == (
        "Local Likelihood Attacks",
        2025,
        ["J. Ward"],
    )
    assert paper.in_local_kb and [s.value for s in paper.found_via] == ["local_kb"]
    papers = [p.paper_id for p in out.state["judge_context"].papers]
    assert len(papers) == len(set(papers))
    # the stored literature gets it too, else the assessment would judge more than retrieved
    lit = [p.paper_id for p in out.state["literature"].papers]
    assert f"arxiv:{PAPER}" in lit and len(lit) == len(set(lit))


def test_other_ideas_are_not_changed(tmp_path: Path) -> None:
    ctx = base.ctx_at(tmp_path)
    ctx.idea_id = "dev-03"
    assert script.add_passages(ctx, load(tmp_path, [entry()])) is ctx


# --------------------------------------------------------------------------- report


def judged_quote(passage_id: str, quote: str, paper: str) -> Any:
    cw = f.closest_work_data(paper_id=paper, quotes=[{"passage_id": passage_id, "quote": quote}])
    return f.novelty_out(closest_work=[cw])


def test_report_marks_quotes_on_added_passages(tmp_path: Path) -> None:
    ctx = script.add_passages(dev01(tmp_path), load(tmp_path, [entry()]))
    steps = [
        pf.structured_reply(judged_quote(TARGET, "Adult, Census and Credit", f"arxiv:{PAPER}"))
    ]
    report = base.run([ctx], [base.config(tmp_path)], steps)
    row = report.rows[0]
    assert row.status == "ok" and row.quote_ids == [TARGET] and row.added_cited == [TARGET]
    md = script.render_markdown(report)
    assert f"{TARGET} (added)" in md
    assert f"{TARGET}: 1/1 runs" in md and f"arxiv:{PAPER}#5:0: 0/1 runs" in md
    assert "added 2" in md and f"arxiv:{PAPER}: 4" not in md
    assert report.added[0].added == ctx.added_ids
    assert report.model_dump(mode="json")["added"][0]["already_present"] == []


def test_quote_on_an_existing_passage_is_not_marked(tmp_path: Path) -> None:
    ctx = script.add_passages(dev01(tmp_path), load(tmp_path, [entry()]))
    report = base.run([ctx], [base.config(tmp_path)], [pf.structured_reply(base.judgement())])
    assert report.rows[0].added_cited == []
    assert f"{f.PASSAGE_A} (added)" not in script.render_markdown(report)


def test_report_without_added_passages_is_unchanged(tmp_path: Path) -> None:
    report = base.run(
        [base.ctx_at(tmp_path)], [base.config(tmp_path)], [pf.structured_reply(base.judgement())]
    )
    md = script.render_markdown(report)
    assert "Added passages" not in md and "Quotes per run" not in md


# --------------------------------------------------------------------------- dry run


def test_worst_case_grows_with_the_added_text_and_dry_run_makes_no_call(tmp_path: Path) -> None:
    plain = dev01(tmp_path)
    added = script.add_passages(plain, load(tmp_path, [entry()]))
    prompts = script.make_prompts(base.config(tmp_path), tmp_path, pf.PROMPTS.directory)
    llm, chat = pf.llm_deps([])
    small = script.estimate_call(plain, llm, prompts, base.SETTINGS)
    big = script.estimate_call(added, llm, prompts, base.SETTINGS)
    assert big > small

    lines = script.dry_run_lines(
        [added],
        [],
        [base.config(tmp_path)],
        base.SETTINGS,
        max_total=5.0,
        llm_factory=lambda s, m: pf.llm_deps([])[0],
        base_prompts=pf.PROMPTS.directory,
    )
    text = "\n".join(lines)
    assert f"{TARGET}  section: Section 36  {len(TEXT_36)} chars" in text
    assert "added passages: 2, already present: 0" in text
    assert f"arxiv:{PAPER}: 2" in text
    assert chat.calls == [] if hasattr(chat, "calls") else True


def test_main_dry_run_with_add_passages_reads_the_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(script, "configure_logging", lambda *a, **k: None)  # global state
    bench = tmp_path / "bench.yaml"
    bench.write_text(yaml.safe_dump([item("dev-01").model_dump(mode="json")]), encoding="utf-8")
    bad = spec_file(tmp_path, [entry(idea="dev-77")])
    argv = ["--context", "c", "--config", "p.md:m", "--max-total", "1", "--benchmark", str(bench)]
    assert script.main([*argv, "--add-passages", str(bad), "--dry-run"]) == 2
    assert "dev-77" in capsys.readouterr().err
