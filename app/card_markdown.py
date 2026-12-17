"""Markdown blocks of the Experiment Card (pure: no chainlit, no plotly).

Every free-text value (hypothesis, rationale, finding messages, quotes, overlap text, error)
goes through ``escape_md`` from the report writer; table cells additionally escape pipes.
Typed values (numbers, Literal options, check ids) are shown as they are.
"""

from __future__ import annotations

import re

from card_model import (
    STATUS_WORD,
    EvidenceView,
    ExperimentCard,
    FindingView,
    ParamRow,
    check_label,
    plural,
    times,
)
from citations import Citations
from shown import md_inline, md_text

from mlsec_planner.agent.planner.report_markdown import escape_md

_DESIGN_FIELDS = ("rationale", "expected_outcome", "falsified_if", "threats_to_validity")


_PIPE = re.compile(r"(\\*)\|")


def strip_sources(label: str) -> str:
    """The verdict label without its " (sources: ...)" tail (plain text, not escaped)."""
    return label.split(" (sources:")[0].rstrip(".")


def cell(text: str) -> str:
    """Table cell: escape_md first, then escape every pipe that is not already escaped
    (a pipe preceded by an odd number of backslashes is escaped; an even number is not)."""
    return _PIPE.sub(
        lambda m: m.group(0) if len(m.group(1)) % 2 else m.group(1) + "\\|", escape_md(text)
    )


_ID_PREFIX = re.compile(r"^[A-Z]\d:\s*")

PARAM_INTRO = (
    "The designer model proposes the values. Code checks every value against the allowed "
    "range of the template before you see it; values outside the range are rejected."
)


def _finding_line(f: FindingView, developer: bool = False) -> str:
    word = STATUS_WORD.get(f.severity, "warn")
    if developer:
        rid = f"{f.row_id} " if f.row_id else ""
        return f"- **{word}** {rid}({f.check}, {f.origin}): {escape_md(f.message)}"
    message = _ID_PREFIX.sub("", f.message)  # the check row id is a developer detail
    return f"- **{word}** ({check_label(f.check)}): {escape_md(message)}"


def error_block(card: ExperimentCard) -> str:
    return f"**Error:** {escape_md(card.error)}" if card.error else ""


def header_block(
    card: ExperimentCard, developer: bool = False, cite: Citations | None = None
) -> str:
    crumb = card.technical_breadcrumb if developer else card.breadcrumb
    lines = [f"_{escape_md(crumb)}_", "", f"## {escape_md(card.title)}"]
    if card.lead:
        lines += ["", md_text(card.lead, cite)]
    lines += [
        "",
        f"**{escape_md(card.banner)}**",
        "",
        f"Verdict: {escape_md(strip_sources(card.verdict_line))}",
    ]
    if card.design_anyway:
        lines += [
            "",
            "Design anyway: the verdict is already done; you chose to design it as a replication.",
        ]
    for f in card.quote_blockers:
        lines += ["", _finding_line(f, developer)]
    c = card.counts
    lines += [
        "",
        f"{c.passed} passed · {plural(c.warnings, 'warning')} · {plural(c.blockers, 'blocker')}",
    ]
    if card.run_grid:
        lines += ["", f"Run grid: {card.run_grid}"]
    return "\n".join(lines)


def checks_block(card: ExperimentCard, developer: bool = False) -> str:
    lines = ["### Critic checks", "", "| Check | Status |", "| --- | --- |"]
    for r in card.checks:
        status = r.detail if r.detail else STATUS_WORD[r.status]
        label = r.label if developer else (r.plain_label or check_label(r.key))
        lines.append(f"| {cell(label)} | {cell(status)} |")
    if card.findings:
        lines += ["", "Findings:"]
        lines += [_finding_line(f, developer) for f in card.findings]
    return "\n".join(lines)


def compute_value(card: ExperimentCard) -> str | None:
    comp = card.compute
    if comp is None:
        return None
    if not comp.estimated:
        value = "not estimated"
        if comp.basis:
            value += f" ({comp.basis})"
        return value
    value = f"{comp.cpu_hours} CPU hours, runnable locally: {comp.runnable_locally}"
    value += f" ({comp.basis})"
    if comp.warnings:
        value += "; warnings: " + "; ".join(comp.warnings)
    return value


def _designer_table(card: ExperimentCard, rows: list[ParamRow], developer: bool) -> list[str]:
    lines = [
        "**Chosen by the designer**",
        "",
        "| Parameter | Value | Allowed range | Why this range | Check |",
        "| --- | --- | --- | --- | --- |",
    ]
    for p in rows:
        check = p.check if developer else p.check_plain
        lines.append(
            f"| {cell(p.label)} | {cell(p.value)} | {cell(p.range_text)} "
            f"| {cell(p.rationale)} | {cell(check)} |"
        )
    value = compute_value(card)
    if value is not None and card.compute is not None:
        tag = card.compute.check if developer else card.compute.check_plain
        lines.append(f"| compute | {cell(value)} |  |  | {cell(tag)} |")
    return lines


def technical_block(card: ExperimentCard) -> str:
    """Developer view: ids, field names, regex bounds."""
    lines = ["### Technical details", ""]
    if card.config is not None:
        lines += [
            f"- Experiment id: {escape_md(card.config.experiment_id)}",
            f"- Template: {escape_md(card.template or 'none')}",
        ]
    lines += [f"- Revision: {card.revision}"]
    ids = [rid for r in card.checks for rid in r.row_ids]
    lines += [f"- Check rows: {', '.join(ids) if ids else 'none'}"]
    if card.params:
        lines += [
            "",
            "| Field | Value | Schema bound | Set by |",
            "| --- | --- | --- | --- |",
        ]
        for p in card.params:
            lines.append(
                f"| {cell(p.name)} | {cell(p.value)} | {cell(p.bound)} | {cell(p.set_by)} |"
            )
    return "\n".join(lines)


def params_block(card: ExperimentCard, developer: bool = False) -> str:
    if card.template_notice:
        return f"### Parameters\n\n{escape_md(card.template_notice)}"
    lines = ["### Parameters", "", PARAM_INTRO, ""]
    designer = [p for p in card.params if p.group == "designer"]
    fixed = [p for p in card.params if p.group == "fixed"]
    lines += _designer_table(card, designer, developer)
    if fixed:
        lines += ["", "**Fixed by the template**", "", "| Parameter | Value |", "| --- | --- |"]
        lines += [f"| {cell(p.label)} | {cell(p.value)} |" for p in fixed]
    return "\n".join(lines)


def design_block(
    card: ExperimentCard, developer: bool = False, cite: Citations | None = None
) -> str:
    by_field: dict[str, list[FindingView]] = {}
    llm: list[FindingView] = []
    for f in card.findings:
        if f.check == "overclaiming" and f.origin == "deterministic" and f.ref in _DESIGN_FIELDS:
            by_field.setdefault(f.ref or "", []).append(f)
        elif f.check == "overclaiming" and f.origin == "llm":
            llm.append(f)

    def with_findings(field: str, body: str) -> list[str]:
        out = [body]
        out += [_finding_line(f, developer) for f in by_field.get(field, [])]
        return out

    lines = ["### Design", "", "**Rationale**", ""]
    lines += with_findings("rationale", md_text(card.rationale, cite))
    lines += ["", "**Expected outcome**", ""]
    lines += with_findings("expected_outcome", md_text(card.expected_outcome, cite))
    lines += ["", "**Falsified if**", ""]
    lines += with_findings("falsified_if", md_text(card.falsified_if, cite))
    lines += ["", "**Threats to validity**", ""]
    lines += [f"- {md_inline(t, cite)}" for t in card.threats_to_validity]
    lines += [_finding_line(f, developer) for f in by_field.get("threats_to_validity", [])]
    if llm:
        lines += ["", "**Overclaiming (LLM check)**", ""]
        lines += [_finding_line(f, developer) for f in llm]
    return "\n".join(lines)


def evidence_entry_lines(
    evidence: tuple[EvidenceView, ...],
    cite: Citations | None = None,
    developer: bool = False,
) -> list[str]:
    """Closest-work entries with their quotes (shared with the Gate 1 view). The heading is the
    author-year label; the plain id follows it in the developer view only."""
    lines: list[str] = []
    for e in evidence:
        heading = escape_md(cite.label(e.paper_id) if cite else e.paper_id)
        if developer and cite is not None and cite.known(e.paper_id):
            heading += f" ({escape_md(e.paper_id)})"
        lines += [
            "",
            f"**{heading}**",
            "",
            f"Overlap: {md_inline(e.overlap, cite)}",
            "",
            f"Difference: {md_inline(e.difference, cite)}",
        ]
        for q in e.quotes:
            text = md_inline(q.text)
            src = escape_md(cite.anchor(q.passage_id) if cite else q.passage_id)
            if developer and cite is not None and cite.known(q.passage_id.partition("#")[0]):
                src += f" ({escape_md(q.passage_id)})"
            if q.verified:
                lines.append(f'- verified: "{text}" ({src})')
            else:
                lines.append(f'- ~~"{text}"~~ not found in source ({src})')
    return lines


def evidence_block(
    card: ExperimentCard, cite: Citations | None = None, developer: bool = False
) -> str:
    lines = [
        "### Evidence for the verdict",
        "",
        "These quotes support the novelty verdict, not the experiment parameters.",
    ]
    if not card.evidence:
        lines += ["", "No closest work cited."]
    lines += evidence_entry_lines(card.evidence, cite, developer)
    return "\n".join(lines)


def actions_text(card: ExperimentCard) -> str:
    c = card.counts
    text = (
        f"The experiment plan is ready for your review (tab Experiment): "
        f"{plural(c.passed, 'check')} passed, {plural(c.warnings, 'warning')}, "
        f"{plural(c.blockers, 'blocker')}. Nothing was executed."
    )
    if card.revisions_left > 0:
        text += f" You can send it back to the designer {times(card.revisions_left)}."
    elif card.revise_note:
        text += f" {card.revise_note}"
    return f"{error_block(card)}\n\n{text}" if card.error else text


def card_markdown(
    card: ExperimentCard, developer: bool = False, cite: Citations | None = None
) -> str:
    """Whole card as Markdown, diagrams excluded. ``developer`` adds the technical detail."""
    blocks = [
        error_block(card),
        header_block(card, developer, cite),
        checks_block(card, developer),
        params_block(card, developer),
        design_block(card, developer, cite),
        evidence_block(card, cite, developer),
        technical_block(card) if developer else "",
    ]
    return "\n\n".join(b for b in blocks if b)
