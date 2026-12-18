"""DeepEval-independent test-case data built from one stored eval run (record + final state).

Pure functions, no I/O, no deepeval import: scripts/run_deepeval.py reads the run directory,
turns the data built here into DeepEval test cases and scores them.

Per run (see docs/decisions/stream-E.md):
- faithfulness: actual_output = the claim section of the writer's Markdown report (sections
  "Verdict", "Closest work", "Gaps" of render_report_markdown, Markdown escapes removed);
  retrieval_context = the passages of the judge context (what the judge saw), one node per
  passage, prefixed with its passage id.
- contextual_precision: same retrieval_context; expected_output built only from existing
  benchmark labels (expected verdict, expected paper ids, the label's "why"). Not applicable
  to items without expected paper ids (no relevant node exists, the score would always be 0)
  or to runs whose item has no label.
- tools_called: the searches the literature workers ran (source, query), descriptive only.
  Tool correctness is not scored: the benchmark has no expected-tools labels.

Retrieved passage text is untrusted data. It is passed on as data; DeepEval's own prompts do
not spotlight it (limitation stated in the report).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict

from mlsec_planner.agent.planner.report_markdown import render_report_markdown
from mlsec_planner.benchmark.novelty import BenchmarkItem
from mlsec_planner.contracts import JudgeContext, LiteratureFindings, ResearchReport

FAITHFULNESS = "faithfulness"
CONTEXTUAL_PRECISION = "contextual_precision"
METRICS: tuple[str, ...] = (FAITHFULNESS, CONTEXTUAL_PRECISION)

CLAIM_SECTIONS = ("Verdict", "Closest work", "Gaps")

# A backslash before ASCII punctuation (escape_md) and the word joiner it inserts.
_MD_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
_WORD_JOINER = "\u2060"
_HEADING = re.compile(r"^## (?P<name>.+?)\s*$")


class RunRef(BaseModel):
    """The fields of a per-run record (scripts/run_eval.py EvalRecord) used here."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    item_id: str
    repeat: int = 1
    outcome: str
    status: str | None = None


class ToolCallData(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str  # source of the search (local_kb, arxiv, ...)
    query: str


class MetricCase(BaseModel):
    """Data of one DeepEval LLMTestCase for one metric."""

    model_config = ConfigDict(frozen=True)

    metric: str
    input: str
    actual_output: str | None = None
    expected_output: str | None = None
    retrieval_context: list[str]


class RunCases(BaseModel):
    """Every case of one run, plus the reason for each metric that has no case."""

    model_config = ConfigDict(frozen=True)

    item_id: str
    repeat: int
    run_id: str | None
    cases: dict[str, MetricCase] = {}
    not_applicable: dict[str, str] = {}  # metric -> reason
    tools_called: list[ToolCallData] = []


def fold(text: str) -> str:
    """Whitespace-collapsed, case-folded text (idea comparison)."""
    return " ".join(text.split()).casefold()


def idea_matches(item: BenchmarkItem, idea: str | None) -> bool:
    return idea is not None and fold(item.idea) == fold(idea)


def unescape_markdown(text: str) -> str:
    """Remove the escapes of report_markdown.escape_md (backslashes, word joiners)."""
    return _MD_ESCAPE.sub(r"\1", text.replace(_WORD_JOINER, ""))


def claim_section(markdown: str) -> str | None:
    """The CLAIM_SECTIONS of a rendered report, in order, without Markdown escapes; None if
    the report has no "Verdict" section."""
    kept: list[str] = []
    keep = False
    seen = False
    for line in markdown.splitlines():
        m = _HEADING.match(line)
        if m:
            keep = m.group("name") in CLAIM_SECTIONS
            seen = seen or m.group("name") == "Verdict"
        if keep:
            kept.append(line)
    if not seen:
        return None
    return unescape_markdown("\n".join(kept)).strip() + "\n"


def context_nodes(context: JudgeContext | None) -> list[str]:
    """One retrieval-context node per judge-context passage, in prompt order."""
    if context is None:
        return []
    return [f"[{p.passage_id}] {p.text}" for p in context.passages]


def expected_output(item: BenchmarkItem) -> str | None:
    """Expected output for contextual precision, from the item's labels only; None when the
    item has no expected paper ids."""
    if not item.expected_ids:
        return None
    verdict = item.expected_verdict.value.replace("_", " ")
    return (
        f"Verdict: {verdict}. Closest prior work: {', '.join(item.expected_ids)}. "
        f"Why: {' '.join(item.why.split())}"
    )


def tools_called(findings: Sequence[LiteratureFindings]) -> list[ToolCallData]:
    return [
        ToolCallData(name=str(getattr(source, "value", source)), query=query)
        for f in findings
        for source, query in f.queries_run
    ]


def build_run_cases(
    run: RunRef,
    state: Mapping[str, Any] | None,
    item: BenchmarkItem | None,
    metrics: Sequence[str] = METRICS,
) -> RunCases:
    """Cases of one run. `state` is the final graph state (None: no checkpoint); `item` the
    benchmark label of run.item_id (None: no label)."""
    unknown = [m for m in metrics if m not in METRICS]
    if unknown:
        raise ValueError(f"unknown metrics {unknown}")
    base = {"item_id": run.item_id, "repeat": run.repeat}
    if run.outcome != "ok":
        return RunCases(
            **base, run_id=None, not_applicable=dict.fromkeys(metrics, f"run {run.outcome}")
        )
    if state is None:
        return RunCases(**base, run_id=None, not_applicable=dict.fromkeys(metrics, "no state"))
    idea = state.get("idea") or ""
    nodes = context_nodes(state.get("judge_context"))
    cases: dict[str, MetricCase] = {}
    skipped: dict[str, str] = {}
    for metric in metrics:
        if not nodes:
            skipped[metric] = "no judge context"
        elif metric == FAITHFULNESS:
            report: ResearchReport | None = state.get("report")
            claims = None
            if report is None:
                skipped[metric] = "no report"
            elif report.assessment is None:
                skipped[metric] = "no assessment in the report"
            else:
                claims = claim_section(render_report_markdown(report))
                if claims is None:
                    skipped[metric] = "no claim section in the report"
            if claims is not None:
                cases[metric] = MetricCase(
                    metric=metric, input=idea, actual_output=claims, retrieval_context=nodes
                )
        elif metric == CONTEXTUAL_PRECISION:
            expected = expected_output(item) if item is not None else None
            if item is None:
                skipped[metric] = "no benchmark label for this item"
            elif expected is None:
                skipped[metric] = "item has no expected paper ids"
            else:
                cases[metric] = MetricCase(
                    metric=metric, input=idea, expected_output=expected, retrieval_context=nodes
                )
    return RunCases(
        **base,
        run_id=state.get("run_id"),
        cases=cases,
        not_applicable=skipped,
        tools_called=tools_called(state.get("findings", [])),
    )
