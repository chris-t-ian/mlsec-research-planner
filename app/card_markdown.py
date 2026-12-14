"""Markdown blocks of the Experiment Card (pure: no chainlit, no plotly).

Every free-text value (hypothesis, rationale, finding messages, quotes, overlap text, error)
goes through ``escape_md`` from the report writer; table cells additionally escape pipes.
Typed values (numbers, Literal options, check ids) are shown as they are.
"""

from __future__ import annotations

import re

from card_model import STATUS_WORD, EvidenceView, ExperimentCard, FindingView

from mlsec_planner.agent.planner.report_markdown import escape_md

_DESIGN_FIELDS = ("rationale", "expected_outcome", "falsified_if", "threats_to_validity")


_PIPE = re.compile(r"(\\*)\|")


def cell(text: str) -> str:
    """Table cell: escape_md first, then escape every pipe that is not already escaped
    (a pipe preceded by an odd number of backslashes is escaped; an even number is not)."""
    return _PIPE.sub(
        lambda m: m.group(0) if len(m.group(1)) % 2 else m.group(1) + "\\|", escape_md(text)
    )


def _finding_line(f: FindingView) -> str:
    word = STATUS_WORD.get(f.severity, "warn")
    rid = f"{f.row_id} " if f.row_id else ""
    return f"- **{word}** {rid}({f.check}, {f.origin}): {escape_md(f.message)}"


def error_block(card: ExperimentCard) -> str:
    return f"**Error:** {escape_md(card.error)}" if card.error else ""


def header_block(card: ExperimentCard) -> str:
    lines = [f"_{escape_md(card.breadcrumb)}_", "", f"## {escape_md(card.title)}"]
    if card.lead:
        lines += ["", escape_md(card.lead)]
    lines += ["", f"**{escape_md(card.banner)}**", "", f"Verdict: {escape_md(card.verdict_line)}"]
    if card.design_anyway:
        lines += [
            "",
            "Design anyway: the verdict is already done; you chose to continue at Gate 1.",
        ]
    for f in card.quote_blockers:
        lines += ["", _finding_line(f)]
    c = card.counts
    lines += ["", f"{c.passed} passed · {c.warnings} warnings · {c.blockers} blockers"]
    if card.run_grid:
        lines += ["", f"Run grid: {card.run_grid}"]
    return "\n".join(lines)


def checks_block(card: ExperimentCard) -> str:
    lines = ["### Critic checks", "", "| Check | Status |", "| --- | --- |"]
    for r in card.checks:
        status = r.detail if r.detail else STATUS_WORD[r.status]
        lines.append(f"| {cell(r.label)} | {cell(status)} |")
    if card.findings:
        lines += ["", "Findings:"]
        lines += [_finding_line(f) for f in card.findings]
    return "\n".join(lines)


def params_block(card: ExperimentCard) -> str:
    if card.template_notice:
        return f"### Parameters\n\n{escape_md(card.template_notice)}"
    lines = [
        "### Parameters",
        "",
        "| Parameter | Value | Schema bound | Set by | Bound rationale | Check |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for p in card.params:
        lines.append(
            f"| {cell(p.name)} | {cell(p.value)} | {cell(p.bound)} | {cell(p.set_by)} "
            f"| {cell(p.rationale)} | {cell(p.check)} |"
        )
    comp = card.compute
    if comp is not None:
        if not comp.estimated:
            value = "not estimated"
            if comp.basis:
                value += f" ({comp.basis})"
            lines.append(f"| compute | {cell(value)} |  |  |  | {cell(comp.check)} |")
        else:
            value = f"{comp.cpu_hours} CPU hours, runnable locally: {comp.runnable_locally}"
            value += f" ({comp.basis})"
            if comp.warnings:
                value += "; warnings: " + "; ".join(comp.warnings)
            lines.append(f"| compute | {cell(value)} |  |  |  | {cell(comp.check)} |")
    return "\n".join(lines)


def design_block(card: ExperimentCard) -> str:
    by_field: dict[str, list[FindingView]] = {}
    llm: list[FindingView] = []
    for f in card.findings:
        if f.check == "overclaiming" and f.origin == "deterministic" and f.ref in _DESIGN_FIELDS:
            by_field.setdefault(f.ref or "", []).append(f)
        elif f.check == "overclaiming" and f.origin == "llm":
            llm.append(f)

    def with_findings(field: str, body: str) -> list[str]:
        out = [body]
        out += [_finding_line(f) for f in by_field.get(field, [])]
        return out

    lines = ["### Design", "", "**Rationale**", ""]
    lines += with_findings("rationale", escape_md(card.rationale))
    lines += ["", "**Expected outcome**", ""]
    lines += with_findings("expected_outcome", escape_md(card.expected_outcome))
    lines += ["", "**Falsified if**", ""]
    lines += with_findings("falsified_if", escape_md(card.falsified_if))
    lines += ["", "**Threats to validity**", ""]
    lines += [f"- {escape_md(t)}" for t in card.threats_to_validity]
    lines += [_finding_line(f) for f in by_field.get("threats_to_validity", [])]
    if llm:
        lines += ["", "**Overclaiming (LLM check)**", ""]
        lines += [_finding_line(f) for f in llm]
    return "\n".join(lines)


def evidence_entry_lines(evidence: tuple[EvidenceView, ...]) -> list[str]:
    """Closest-work entries with their quotes (shared with the Gate 1 view)."""
    lines: list[str] = []
    for e in evidence:
        lines += [
            "",
            f"**{escape_md(e.paper_id)}**",
            "",
            f"Overlap: {escape_md(e.overlap)}",
            "",
            f"Difference: {escape_md(e.difference)}",
        ]
        for q in e.quotes:
            text = escape_md(q.text)
            if q.verified:
                lines.append(f'- verified: "{text}" ({escape_md(q.passage_id)})')
            else:
                lines.append(f'- ~~"{text}"~~ not found in source ({escape_md(q.passage_id)})')
    return lines


def evidence_block(card: ExperimentCard) -> str:
    lines = [
        "### Evidence for the verdict",
        "",
        "These quotes support the novelty verdict, not the experiment parameters.",
    ]
    if not card.evidence:
        lines += ["", "No closest work cited."]
    lines += evidence_entry_lines(card.evidence)
    return "\n".join(lines)


def actions_text(card: ExperimentCard) -> str:
    text = f"Revisions left: {card.revisions_left}"
    return f"{text}\n\n{card.revise_note}" if card.revise_note else text


def card_markdown(card: ExperimentCard) -> str:
    """Whole card as Markdown, diagrams excluded."""
    blocks = [
        error_block(card),
        header_block(card),
        checks_block(card),
        params_block(card),
        design_block(card),
        evidence_block(card),
    ]
    return "\n\n".join(b for b in blocks if b)
