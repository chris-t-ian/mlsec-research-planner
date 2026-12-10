"""O3, the LLM overclaiming check of the critic (docs/critic-checks.md row O3, D36, D37).

One structured call (OverclaimOut) on CriticDeps.llm. Assessment, design and config derive
from retrieved text or LLM output and are spotlighted; only the labels of the prompt files are
instructions. Every item must quote the design verbatim, else the code drops it. A failed or
budget-skipped check never fails the run: the node adds a marker finding and Gate 2 and the
report show the matching warning (`critic_warnings`).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Literal

from mlsec_planner.agent.planner.deps import CriticDeps
from mlsec_planner.agent.planner.llm_client import (
    fits_budget,
    guarded_node_call,
    structured_prompt_tokens,
    worst_case_cost,
)
from mlsec_planner.agent.planner.prompt_files import PromptFiles
from mlsec_planner.agent.planner.spotlight import new_boundary, untrusted_block
from mlsec_planner.contracts import (
    CheckName,
    CriticFinding,
    CriticReport,
    ExperimentDesign,
    LLMCall,
    NoveltyAssessment,
    OverclaimOut,
    PlannerState,
    RunStatus,
    normalize_for_quote_match,
    quote_matches,
    spent_usd,
)
from mlsec_planner.generation.prompts import sanitize_source_text

logger = logging.getLogger(__name__)

FAILED_WARNING = "overclaiming check failed"
SKIPPED_WARNING = "overclaiming check skipped (budget)"
# Marker findings carry the warning text as message; critic_warnings reads them back.
_MARKERS = (FAILED_WARNING, SKIPPED_WARNING)

# One call, one parse retry with feedback (llm.py): the worst case the budget check reserves.
MAX_ATTEMPTS = 2
# The prompt asks for a claim of 20 to 300 characters; the code enforces it (D37).
MIN_CLAIM_CHARS = 20
MAX_CLAIM_CHARS = 300
MAX_REF_CHARS = 120
MAX_MESSAGE_CHARS = 800

Outcome = Literal["ok", "failed", "skipped"]


@dataclass
class OverclaimResult:
    outcome: Outcome
    findings: list[CriticFinding] = field(default_factory=list)
    calls: list[LLMCall] = field(default_factory=list)


def critic_warnings(report: CriticReport | None) -> list[str]:
    """Warnings for Gate 2 and ResearchReport.warnings: the O3 marker findings of the report."""
    if report is None:
        return []
    return [f.message for f in report.findings if is_marker(f)]


def is_marker(f: CriticFinding) -> bool:
    return (
        f.check == CheckName.OVERCLAIMING and f.origin == "llm" and f.message in _MARKERS
    )  # real O3 findings start with "O3:"


def _marker(message: str) -> CriticFinding:
    return CriticFinding(
        check=CheckName.OVERCLAIMING,
        origin="llm",
        severity="warning",
        target="design",
        message=message,
        ref=None,
    )


# ---------------------------------------------------------------------------- prompt


def design_spans(design: ExperimentDesign) -> list[str]:
    """The design text a claim may quote: each prose field and each threat on its own, so a
    span cannot straddle two fields."""
    d = design.design
    return [d.rationale, d.expected_outcome, d.falsified_if, *d.threats_to_validity]


def _design_text(design: ExperimentDesign) -> str:
    d = design.design
    threats = "\n".join(f"- {t}" for t in d.threats_to_validity) or "none"
    return (
        f"rationale: {d.rationale}\nexpected_outcome: {d.expected_outcome}\n"
        f"falsified_if: {d.falsified_if}\nthreats_to_validity:\n{threats}"
    )


def _assessment_text(a: NoveltyAssessment) -> str:
    j = a.judgement
    gaps = "\n".join(f"- {g}" for g in j.open_gaps) or "none"
    closest = "\n".join(
        f"{c.paper_id}\noverlap: {c.overlap}\ndifference: {c.difference}" for c in j.closest_work
    )
    return f"verdict: {a.label}\nopen_gaps:\n{gaps}\nclosest_work:\n{closest or 'none'}"


def _config_text(design: ExperimentDesign) -> str | None:
    if design.config is None:
        return None
    return "\n".join(f"{k}: {v}" for k, v in design.config.model_dump(mode="json").items())


def overclaim_prompt(
    prompts: PromptFiles, idea: str, assessment: NoveltyAssessment, design: ExperimentDesign
) -> tuple[str, str]:
    """(system, user) of O3. Assessment, design and config are spotlighted; a prose-only
    design has the config "none"."""
    boundary = new_boundary()
    config = _config_text(design)
    user = prompts.render(
        "critic_overclaim_user",
        idea=idea,
        assessment=untrusted_block(boundary, {"kind": "assessment"}, _assessment_text(assessment)),
        design=untrusted_block(boundary, {"kind": "design"}, _design_text(design)),
        config=untrusted_block(boundary, {"kind": "config"}, config) if config else "none",
    )
    return prompts.load("critic_overclaim"), user


# ---------------------------------------------------------------------------- findings


def _truncate(text: str, limit: int) -> str:
    """Cut at a word boundary where there is one, with an ellipsis; never mid-character."""
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    head, sep, _ = cut.rpartition(" ")
    return (head if sep and len(head) >= limit // 2 else cut).rstrip() + "…"


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _verbatim(claim: str, spans: list[str]) -> bool:
    c = claim.strip()
    # Minimum on the normalised claim (D39): hyphens, $ and soft hyphens do not count, so a
    # claim of filler characters cannot match anything.
    if len(normalize_for_quote_match(c)) < MIN_CLAIM_CHARS or len(c) > MAX_CLAIM_CHARS:
        return False
    # The model saw the sanitized text (fake delimiters replaced), so accept either form.
    return any(quote_matches(c, s) or quote_matches(c, sanitize_source_text(s)) for s in spans)


def findings_from(out: OverclaimOut, design: ExperimentDesign) -> tuple[list[CriticFinding], int]:
    """(findings, number of dropped items). An item whose claim is not a verbatim span of the
    design text is dropped; the prompt demands verbatim claims, this enforces it."""
    spans = design_spans(design)
    findings: list[CriticFinding] = []
    dropped = 0
    for item in out.items:
        if not _verbatim(item.claim, spans):
            dropped += 1
            continue
        message = _truncate(
            f"O3: {_one_line(item.problem)} Suggested: {_one_line(item.suggested_rewrite)}",
            MAX_MESSAGE_CHARS,
        )
        findings.append(
            CriticFinding(
                check=CheckName.OVERCLAIMING,
                origin="llm",
                severity="warning",
                target="design",
                message=message,
                ref=_truncate(_one_line(item.claim), MAX_REF_CHARS),
            )
        )
    return findings, dropped


# ---------------------------------------------------------------------------- the call


def run_overclaim_check(
    state: PlannerState,
    deps: CriticDeps,
    assessment: NoveltyAssessment,
    design: ExperimentDesign,
) -> OverclaimResult:
    """O3 for one design. Never stops the run: the result says whether the
    check is ok, failed (parse failure after the retry, HTTP error, tokenizer error) or skipped
    (budget). A prompt error raises: it is a configuration bug (D39).

    Budget: before the call, MAX_ATTEMPTS times the worst-case cost of the real prompt must
    fit what is left of the run budget, else the check is skipped; the guarded call checks
    every attempt again (llm_client.guarded_call) and a refusal there is a skip as well.
    """
    llm = deps.llm
    # A prompt error (missing file, placeholder mismatch) is a configuration bug, caught at
    # graph build (prompt_check.py); it is not converted to a marker here (D39).
    system, user = overclaim_prompt(deps.prompts, state["idea"], assessment, design)
    try:
        tokens = structured_prompt_tokens(llm, OverclaimOut, system, user)
    except Exception as exc:  # a tokenizer error is not a prompt error and must not stop the run
        logger.warning("critic O3: token count failed: %s", type(exc).__name__)
        return OverclaimResult("failed")
    estimate = MAX_ATTEMPTS * worst_case_cost(tokens, llm.max_tokens, llm.price)
    if not fits_budget(spent_usd(state), estimate, state.get("budget_usd", 0.0)):
        logger.info("critic O3: skipped, needs $%.4f", estimate)
        return OverclaimResult("skipped")
    out, update = guarded_node_call(state, llm, "critic", OverclaimOut, system, user)
    calls: list[LLMCall] = list(update["llm_calls"])
    if out is None:
        status = update.get("status")
        return OverclaimResult(
            "skipped" if status == RunStatus.BUDGET_EXHAUSTED else "failed", [], calls
        )
    findings, dropped = findings_from(out, design)
    logger.info(
        "critic O3: %d items, %d dropped (claim not verbatim), %d findings",
        len(out.items),
        dropped,
        len(findings),
    )
    return OverclaimResult("ok", findings, calls)


def marker_for(result: OverclaimResult) -> CriticFinding | None:
    if result.outcome == "failed":
        return _marker(FAILED_WARNING)
    if result.outcome == "skipped":
        return _marker(SKIPPED_WARNING)
    return None
