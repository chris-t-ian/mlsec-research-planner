"""Loader for the novelty benchmark (``benchmarks/novelty/*.yaml``).

The YAML files are ground truth owned by Chris: this module only parses and validates them.
Verdict, topic and paper-id rules come from ``contracts.py`` so the benchmark cannot drift
from what the agent is allowed to output.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import yaml
from pydantic import Field, ValidationError

# StrictModel: extra="forbid", frozen=True, strips whitespace.
from mlsec_planner.contracts import PaperId, StrictModel, Topic, Verdict


class SearchLog(StrictModel):
    """How a "no prior work found" label was established (manual literature search)."""

    date: dt.date
    searched_by: str = Field(min_length=1)
    queries: list[str] = Field(min_length=1)
    result: str = Field(min_length=1)
    scholar_check: str = Field(min_length=1)


class BenchmarkItem(StrictModel):
    """One labelled research idea."""

    id: str = Field(min_length=1)
    idea: str = Field(min_length=1)
    notes: str | None = None
    """Design guidance for humans (e.g. how to steer Gate 1).

    Must NEVER be passed to the agent: it would leak the expected answer. Build the agent's
    input with :func:`agent_input`, which returns only ``idea``.
    """
    expected_verdict: Verdict
    acceptable_verdicts: list[Verdict] = Field(min_length=1)
    expected_ids: list[PaperId]
    neighbor_ids: list[PaperId]
    expected_topic: Topic
    why: str = Field(min_length=1)
    search_log: SearchLog | None = None


def agent_input(item: BenchmarkItem) -> str:
    """The text the agent sees for ``item``: the idea only, never notes or labels."""
    return item.idea


def load_benchmark(path: Path) -> list[BenchmarkItem]:
    """Load and validate a novelty benchmark YAML file (a list of items)."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or []
    if not isinstance(raw, list):
        raise ValueError(f"{path} must contain a YAML list")
    items: list[BenchmarkItem] = []
    for i, entry in enumerate(raw):
        try:
            items.append(BenchmarkItem.model_validate(entry))
        except ValidationError as exc:
            label = entry.get("id", f"#{i + 1}") if isinstance(entry, dict) else f"#{i + 1}"
            raise ValueError(f"{path}: invalid benchmark item {label}: {exc}") from exc
    return items
