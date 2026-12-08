"""Offline validation of the novelty dev benchmark (benchmarks/novelty/dev.yaml)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from mlsec_planner.benchmark import BenchmarkItem, agent_input, load_benchmark
from mlsec_planner.contracts import Verdict
from mlsec_planner.ingest.arxiv_fetch import load_paper_list

ROOT = Path(__file__).resolve().parent.parent
DEV = ROOT / "benchmarks" / "novelty" / "dev.yaml"
PAPERS = ROOT / "data" / "papers.yaml"

FOUND = {Verdict.ALREADY_DONE, Verdict.PARTIALLY_DONE}


@pytest.fixture(scope="module")
def items() -> list[BenchmarkItem]:
    return load_benchmark(DEV)


@pytest.fixture(scope="module")
def corpus_ids() -> set[str]:
    return {f"arxiv:{e.arxiv_id}" for e in load_paper_list(PAPERS)}


def test_dev_loads_five_unique_items(items: list[BenchmarkItem]) -> None:
    assert len(items) == 5
    ids = [i.id for i in items]
    assert len(set(ids)) == len(ids)


def test_expected_verdict_is_acceptable(items: list[BenchmarkItem]) -> None:
    for item in items:
        assert item.expected_verdict in item.acceptable_verdicts, item.id


def test_expected_ids_iff_prior_work(items: list[BenchmarkItem]) -> None:
    for item in items:
        assert bool(item.expected_ids) == (item.expected_verdict in FOUND), item.id


def test_no_prior_work_items_have_search_log(items: list[BenchmarkItem]) -> None:
    for item in items:
        if item.expected_verdict == Verdict.NO_PRIOR_WORK_FOUND:
            assert item.search_log is not None, item.id


def test_scholar_checks_done(items: list[BenchmarkItem]) -> None:
    for item in items:
        if item.search_log is not None:
            assert not item.search_log.scholar_check.startswith("TODO"), item.id


def test_benchmark_mix(items: list[BenchmarkItem], corpus_ids: set[str]) -> None:
    assert any(
        i.expected_verdict == Verdict.ALREADY_DONE and set(i.expected_ids) & corpus_ids
        for i in items
    ), "need an already_done item answerable from the local corpus"
    assert any(i.expected_ids and not set(i.expected_ids) & corpus_ids for i in items), (
        "need an item whose expected papers are all outside the local corpus"
    )
    verdicts = {i.expected_verdict for i in items}
    assert Verdict.PARTIALLY_DONE in verdicts
    assert Verdict.NO_PRIOR_WORK_FOUND in verdicts


def test_agent_input_never_contains_notes(items: list[BenchmarkItem]) -> None:
    with_notes = [i for i in items if i.notes]
    assert with_notes, "dev.yaml should exercise the notes field"
    for item in items:
        text = agent_input(item)
        assert text == item.idea
        if item.notes:
            assert item.notes not in text
            assert item.notes.split(".")[0] not in text  # not even a fragment


def test_corpus_membership_report(items: list[BenchmarkItem], corpus_ids: set[str]) -> None:
    """Prints which expected/neighbor ids are in data/papers.yaml (run with -s). No asserts."""
    for item in items:
        exp_in = [p for p in item.expected_ids if p in corpus_ids]
        exp_out = [p for p in item.expected_ids if p not in corpus_ids]
        nb_in = [p for p in item.neighbor_ids if p in corpus_ids]
        nb_out = [p for p in item.neighbor_ids if p not in corpus_ids]
        print(
            f"\n{item.id} ({item.expected_verdict.value}):"
            f"\n  expected in corpus: {exp_in or '-'}   outside: {exp_out or '-'}"
            f"\n  neighbor in corpus: {nb_in or '-'}   outside: {nb_out or '-'}"
        )


def test_loader_rejects_unknown_fields_and_bad_verdicts(tmp_path: Path) -> None:
    base = {
        "id": "x",
        "idea": "an idea",
        "expected_verdict": "already_done",
        "acceptable_verdicts": ["already_done"],
        "expected_ids": ["arxiv:2401.00001"],
        "neighbor_ids": [],
        "expected_topic": "other",
        "why": "because",
    }
    BenchmarkItem.model_validate(base)
    for bad in ({"extra": 1}, {"expected_verdict": "novel"}, {"expected_ids": ["2401.00001"]}):
        with pytest.raises(ValidationError):
            BenchmarkItem.model_validate(base | bad)
    f = tmp_path / "bad.yaml"
    f.write_text("- {id: y}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid benchmark item y"):
        load_benchmark(f)
