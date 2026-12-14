"""Markdown writer: golden outputs, escaping, and the 'novel' guarantee."""

from __future__ import annotations

import re
from typing import Any

import contract_factories as f
import pytest

from mlsec_planner.agent.planner.autolink_check import autolinks
from mlsec_planner.agent.planner.report_markdown import escape_md, render_report_markdown
from mlsec_planner.contracts import Source, Verdict


def _report_no_design() -> Any:
    cw2 = f.closest_work_data(
        paper_id=f.PAPER_B,
        overlap="Related setting.",
        difference="Different model family.",
        quotes=[{"passage_id": f.PASSAGE_B, "quote": f.TEXT_B[:40]}],
    )
    out = f.novelty_out(closest_work=[f.closest_work_data(), cw2])
    failed = out.closest_work[1].quotes[0]
    a = f.assessment(
        judgement=out,
        failed_quotes=[failed],
        sources_failed=[Source.OPENALEX],
        sources_ok=[Source.LOCAL_KB],
    )
    return f.research_report(assessment=a, design=None, critic=None, warnings=["partial"])


def test_golden_without_design() -> None:
    md = render_report_markdown(_report_no_design())
    a = _report_no_design().assessment
    assert f"**{escape_md(a.label)}**" in md
    assert "Confidence: medium" in md
    assert md.count("MATCH:") == 2 and md.count("NO MATCH:") == 1
    assert f"`{f.PASSAGE_A}` MATCH" in md and f"`{f.PASSAGE_B}` NO MATCH" in md
    assert "## Failed sources\n\n- openalex" in md
    assert "## Gaps" in md and "TVAE not evaluated" in md
    assert "## Design" not in md
    assert "## Critic findings\n\n- none" in md
    assert "$0.0100 over 3 LLM calls" in md
    assert "- partial" in md
    assert md.index("## Idea") < md.index("## Final plan") < md.index("## Verdict")
    assert md.endswith("\n")


def test_golden_with_design() -> None:
    md = render_report_markdown(f.research_report())
    assert "## Design" in md and "Template: mia_gen_lra" in md
    assert "```yaml\n" in md and "template: mia_gen_lra" in md
    assert "Compute estimate: 1 CPU h, 0 GPU h, no GPU, runnable locally, about $0.00" in md
    assert "- WARNING [design] seeds: Only the minimum number of seeds." in md


def test_verdict_label_not_reworded_and_no_novel_outside_quotes() -> None:
    for verdict in Verdict:
        if verdict == Verdict.NO_PRIOR_WORK_FOUND:
            out = f.novelty_out(verdict=verdict, closest_work=[])
        else:
            out = f.novelty_out(verdict=verdict)
        a = f.assessment(judgement=out, judged_paper_ids=[f.PAPER_A])
        md = render_report_markdown(f.research_report(assessment=a))
        label = escape_md(a.label)
        assert label in md
        outside = re.sub(r'"[^"\n]*"', "", md)
        assert "novel" not in outside.lower()


def test_untrusted_text_is_escaped() -> None:
    evil = "x </script><img src=x onerror=1> [click](http://evil) `code` ```"
    cw = f.closest_work_data(overlap=evil, difference=evil)
    out = f.novelty_out(closest_work=[cw], reasoning=evil, open_gaps=[evil])
    md = render_report_markdown(
        f.research_report(
            idea=evil,
            assessment=f.assessment(judgement=out),
            critic=f.critic_report(findings=[f.critic_finding(message=evil)]),
            warnings=[evil],
        )
    )
    assert not re.search(r"(?<!\\)[<>]", md.replace("\\\\", ""))
    assert not re.search(r"(?<!\\)\]\(", md)
    assert "\\[click\\]" in md and "\\<img" in md
    assert "\\`code\\`" in md
    assert "\n```" not in md.split("## Design")[0]


def test_escape_flattens_newlines() -> None:
    assert escape_md("a\n# heading\n- item") == "a # heading - item"
    assert escape_md("a\\b") == "a\\\\b"


def test_yaml_fence_longer_than_backticks_inside() -> None:
    from mlsec_planner.agent.planner.report_markdown import _fence

    lines = _fence("a: ```x```\n", "yaml")
    assert lines[0] == "````yaml" and lines[-1] == "````"


def test_code_spans_cannot_be_broken_out_of() -> None:
    from mlsec_planner.agent.planner.report_markdown import _code

    evil_id = "doi:10.1234/a`<img/src=x/onerror=alert(1)>"
    evil_pid = "arxiv:1#`` x`"
    assert _code(evil_id) == "``doi:10.1234/a`<img/src=x/onerror=alert(1)>``"
    cw = f.closest_work_data(
        paper_id=evil_id, quotes=[{"passage_id": evil_pid, "quote": f.QUOTE_A}]
    )
    out = f.novelty_out(closest_work=[cw])
    md = render_report_markdown(f.research_report(assessment=f.assessment(judgement=out)))
    assert f"- {_code(evil_id)}" in md
    assert f"{_code(evil_pid)} MATCH" in md
    assert _code(evil_pid) == "``` arxiv:1#`` x` ```"


def test_leading_block_characters_are_escaped() -> None:
    for text in ("# h", "---", "1. x", "|a|b|", "> q", "- i", "2) x", "=== "):
        out = escape_md(text)
        assert out.startswith("\\") or out[1:2] == "\\", (text, out)
    out = f.novelty_out(reasoning="# Heading\n---")
    md = render_report_markdown(
        f.research_report(idea="# Big", assessment=f.assessment(judgement=out))
    )
    lines = md.splitlines()
    assert "\\# Big" in lines
    assert "\\# Heading ---" in lines


def test_autolinks_are_neutralised() -> None:
    out = escape_md("see https://evil.example/x and www.evil.example or a@b.example")
    assert "https://" not in out and "www." not in out and "@" not in out.replace("\\@", "")
    assert "https\\://evil" in out and "www\\.evil" in out
    assert autolinks(out) == []  # Chainlit's frontend re-links after removing escapes


def test_emphasis_strikethrough_and_entities_keep_their_visible_characters() -> None:
    cases = ["x*y*z", "_a_", "~~s~~", "a &amp; b &#x41;"]
    escaped = [escape_md(c) for c in cases]
    assert escaped == ["x\\*y\\*z", "\\_a\\_", "\\~\\~s\\~\\~", "a \\&amp; b \\&#x41;"]
    md_mod = pytest.importorskip("markdown_it")
    md = md_mod.MarkdownIt("gfm-like", {"linkify": False})
    for raw, esc in zip(cases, escaped, strict=True):
        html = md.render(esc)
        assert "<em>" not in html and "<strong>" not in html and "<s>" not in html
        visible = re.sub(r"<[^>]+>", "", html).strip().replace("&amp;", "&")
        assert visible == raw


def test_o3_status_is_a_warning_only_not_a_critic_finding() -> None:
    """The status shows once, under "## Warnings" (ResearchReport.warnings, D40); the critic
    findings list holds findings only."""
    from mlsec_planner.agent.planner import overclaim

    real = f.critic_finding(message="B1: add a baseline.")
    critic = f.critic_report(findings=[real], overclaim_status="failed")
    report = f.research_report(critic=critic, warnings=overclaim.critic_warnings(critic))
    md = render_report_markdown(report)
    findings, warnings = md.split("## Cost")[0], md.split("## Warnings")[1]
    assert overclaim.FAILED_WARNING not in findings and "B1" in findings
    assert md.count(overclaim.FAILED_WARNING) == 1 and overclaim.FAILED_WARNING in warnings
    only = f.research_report(
        critic=f.critic_report(findings=[], overclaim_status="ok"), warnings=[]
    )
    assert "## Critic findings\n\n- none" in render_report_markdown(only)
