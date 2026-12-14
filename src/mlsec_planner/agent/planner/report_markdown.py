"""Markdown rendering of a ResearchReport. Pure function, no LLM, no I/O.

Everything that comes from retrieved text or an LLM (idea, plan, reasoning, quotes, gaps,
design prose, findings) is escaped so it cannot inject HTML, links or code fences. The
verdict line is NoveltyAssessment.label, never reworded. Config YAML goes into a fenced
block whose fence is longer than any backtick run inside it.
"""

from __future__ import annotations

import re

import yaml

from mlsec_planner.contracts import (
    CriticFinding,
    ExperimentDesign,
    NoveltyAssessment,
    QuoteOut,
    ResearchReport,
)
from mlsec_planner.security.output_filter import filter_markdown

_SPECIAL = re.compile(r"([\\`\[\]<>*_~&])")
_AUTOLINK_SCHEME = re.compile(r"://")
_AUTOLINK_WWW = re.compile(r"(?i)(www)\.")
_WORD_JOINER = "\u2060"
# Chainlit's frontend (remark-gfm) re-links text AFTER removing backslash escapes, so the
# escapes above do not stop it (see autolink_check). Its regexes need the previous character
# to be start, whitespace or punctuation and the local part right before "@": a word joiner
# in front of every scheme / www and before every "@" defeats both without changing the text.
_AUTOLINK_START = re.compile(r"(?i)(https?\\://|www\\\.)")
_LEADING_BLOCK = re.compile(r"^(?:([#>|=+*-])|(\d{1,9})([.)]))")


def escape_md(text: str) -> str:
    """Escape backslash, backtick, square brackets, angle brackets, `*`, `_`, `~`
    and `&`; flatten newlines so untrusted text cannot start a heading, list or fence of
    its own. A leading block character ("# ", "---", "1. ", "|", ">") is escaped,
    and GFM extended autolinks (scheme://, www., e-mail addresses) are broken up so no
    link is created."""
    flat = " ".join(text.split())
    flat = _SPECIAL.sub(r"\\\1", flat)
    flat = _AUTOLINK_SCHEME.sub(r"\\://", flat)
    flat = _AUTOLINK_WWW.sub(r"\1\\.", flat)
    flat = flat.replace("@", _WORD_JOINER + "\\@")
    flat = _AUTOLINK_START.sub(lambda m: _WORD_JOINER + m.group(1), flat)
    return _LEADING_BLOCK.sub(
        lambda m: f"\\{m.group(1)}" if m.group(1) else f"{m.group(2)}\\{m.group(3)}", flat
    )


def filter_llm_text(text: str) -> str:
    """``text`` with non-allowlisted images and links removed (security.output_filter).

    Display only, on a copy: stored contract values (quotes, config) stay as they are, so
    quote verification never sees filtered text."""
    return filter_markdown(text).text


def escape_llm_text(text: str) -> str:
    """filter_llm_text, then escape_md: for LLM or retrieved text the app renders. Escaping
    alone leaves no live link or image (tests/planner/test_output_filter_core.py renders the
    report to HTML to prove it); this also removes the external target and leaves a visible
    "(external link removed)" notice. Never for config YAML or other non-markdown values."""
    return escape_md(filter_llm_text(text))


def _code(text: str) -> str:
    """Inline code span with a delimiter longer than any backtick run; padded with spaces
    only when the text starts or ends with a backtick."""
    flat = " ".join(text.split())
    longest = max((len(m) for m in re.findall(r"`+", flat)), default=0)
    d = "`" * (longest + 1)
    pad = " " if flat.startswith("`") or flat.endswith("`") else ""
    return f"{d}{pad}{flat}{pad}{d}"


def _fence(body: str, lang: str) -> list[str]:
    longest = max((len(m) for m in re.findall(r"`+", body)), default=0)
    fence = "`" * max(3, longest + 1)
    return [f"{fence}{lang}", body.rstrip("\n"), fence]


def _bullets(items: list[str]) -> list[str]:
    return [f"- {escape_md(i)}" for i in items] or ["- none"]


def _quote_lines(a: NoveltyAssessment, q: QuoteOut) -> str:
    failed = any(f.passage_id == q.passage_id and f.quote == q.quote for f in a.failed_quotes)
    mark = "NO MATCH" if failed else "MATCH"
    return f'  - {_code(q.passage_id)} {mark}: "{escape_md(q.quote)}"'


def _assessment(a: NoveltyAssessment) -> list[str]:
    out = [
        "## Verdict",
        "",
        f"**{escape_md(a.label)}**",
        "",
        f"Confidence: {a.confidence}",
        "",
        escape_md(a.judgement.reasoning),
        "",
        "## Closest work",
        "",
    ]
    if not a.judgement.closest_work:
        out += ["none", ""]
    for cw in a.judgement.closest_work:
        out += [
            f"- {_code(cw.paper_id)}",
            f"  - Overlap: {escape_md(cw.overlap)}",
            f"  - Difference: {escape_md(cw.difference)}",
            "  - Quotes:",
        ]
        out += [_quote_lines(a, q) for q in cw.quotes]
    out += ["", "## Gaps", "", *_bullets(a.judgement.open_gaps)]
    out += ["", "## Failed sources", ""]
    out += [f"- {s}" for s in a.sources_failed] or ["- none"]
    return [*out, ""]


def _design(d: ExperimentDesign) -> list[str]:
    out = ["## Design", "", f"Template: {d.template or 'none (prose-only design)'}", ""]
    out += [
        f"Rationale: {escape_md(d.design.rationale)}",
        "",
        f"Expected outcome: {escape_md(d.design.expected_outcome)}",
        "",
        f"Falsified if: {escape_md(d.design.falsified_if)}",
        "",
        "Threats to validity:",
        "",
        *_bullets(d.design.threats_to_validity),
    ]
    if d.config is not None:
        body = yaml.safe_dump(d.config.model_dump(mode="json"), sort_keys=False)
        out += ["", "Config:", "", *_fence(body, "yaml")]
    if d.estimate is not None:
        e = d.estimate
        out += [
            "",
            "Compute estimate: "
            f"{e.cpu_hours:g} CPU h, {e.gpu_hours:g} GPU h, "
            f"{'needs GPU' if e.needs_gpu else 'no GPU'}, "
            f"{'runnable locally' if e.runnable_locally else 'not runnable locally'}, "
            f"about ${e.est_usd:.2f}",
            "",
            f"Basis: {escape_md(e.basis)}",
        ]
        out += [f"- Warning: {escape_md(w)}" for w in e.warnings]
    return [*out, ""]


def _finding(f: CriticFinding) -> str:
    ref = f" ({escape_md(f.ref)})" if f.ref else ""
    return f"- {f.severity.upper()} [{f.target}] {f.check}{ref}: {escape_md(f.message)}"


def render_report_markdown(report: ResearchReport) -> str:
    """Render the report as Markdown (see module docstring)."""
    out = [f"# Research plan report ({report.run_id})", "", f"Status: {report.status.value}", ""]
    out += ["## Idea", "", escape_md(report.idea), ""]
    out += ["## Final plan", ""]
    if report.plans:
        plan = report.plans[-1].plan
        out += [f"Topic: {plan.topic or 'unsure'}", "", "Sub-questions:", ""]
        out += [f"- {q.id}: {escape_md(q.question)}" for q in plan.sub_questions]
    else:
        out += ["none"]
    out += [""]
    if report.assessment is not None:
        out += _assessment(report.assessment)
    else:
        out += ["## Verdict", "", "No assessment (the run ended before the judge).", ""]
    if report.design is not None:
        out += _design(report.design)
    out += ["## Critic findings", ""]
    # the O3 status (failed/skipped) appears once, as a warning under "## Warnings" (D40)
    findings = report.critic.findings if report.critic else []
    out += [_finding(f) for f in findings] or ["- none"]
    out += ["", "## Cost", "", f"${report.cost_usd:.4f} over {report.n_llm_calls} LLM calls", ""]
    out += ["## Warnings", "", *_bullets(report.warnings)]
    return "\n".join(out) + "\n"
