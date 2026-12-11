"""Deterministic critic checks. Rows and thresholds are docs/critic-checks.md v1.0 (Chris).

Every finding names its row id ("B1: ..."), is friendly, and carries no submitted free text
beyond the field name or value needed to fix it. O3 (the LLM overclaiming item) is not here.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from mlsec_planner.agent.planner.quote_check import quote_failure_reason
from mlsec_planner.contracts import (
    CheckName,
    CriticFinding,
    ExperimentDesign,
    JudgeContext,
    MIAGenLRAConfig,
    NoveltyAssessment,
    QuoteOut,
    SAEFeatureSuppressionConfig,
    Verdict,
    quote_matches,
)

# The quote check compares quotes with this function and nothing else: the judge node and
# the critic share one definition of "verbatim" (contracts.quote_matches).
QUOTE_MATCHER: Callable[[str, str], bool] = quote_matches

# Thresholds, one named constant per row (docs/critic-checks.md).
MIN_BASELINES_MIA = 2  # B2
RECOMMENDED_SEEDS = 5  # S1, Ward et al. use 5
MIN_SAE_PROMPTS = 100  # N4
# N5: d_sae per SAE release. Exactly one entry, taken from the table; invent no others.
SAE_D_SAE: dict[str, int] = {"gpt2-small-res-jb": 24576}
# O1: phrases (case-insensitive, whole words) in design.rationale / design.expected_outcome.
OVERCLAIM_PHRASES: tuple[str, ...] = ("novel", "first to", "never been")
OVERCLAIM_FIELDS_O1: tuple[str, ...] = ("rationale", "expected_outcome")
# O2: metric that never carries a claim, searched in these DesignOut fields.
FORBIDDEN_CLAIM_METRIC = "tpr_at_fpr_0"
OVERCLAIM_FIELDS_O2: tuple[str, ...] = ("expected_outcome", "falsified_if")


def _phrase_re(phrase: str) -> re.Pattern[str]:
    """Whole-word, case-insensitive; any whitespace run (newline, double space) between words."""
    words = r"\s+".join(re.escape(w) for w in phrase.split())
    return re.compile(rf"\b{words}\b", re.IGNORECASE)


_PHRASE_RES = {p: _phrase_re(p) for p in OVERCLAIM_PHRASES}
_O2_RE = re.compile(rf"(?<!\w){FORBIDDEN_CLAIM_METRIC}(?!\w|\.\d)", re.IGNORECASE)
_SAFE_RELEASE = re.compile(r"[A-Za-z0-9._\-]{1,60}")


def _finding(
    check: CheckName,
    severity: str,
    target: str,
    message: str,
    ref: str | None,
    origin: str = "deterministic",
) -> CriticFinding:
    return CriticFinding(
        check=check,
        origin=origin,  # type: ignore[arg-type]
        severity=severity,  # type: ignore[arg-type]
        target=target,  # type: ignore[arg-type]
        message=message[:800],
        ref=ref,
    )


def _failed_pairs(assessment: NoveltyAssessment) -> set[tuple[str, str]]:
    return {(q.passage_id, q.quote) for q in assessment.failed_quotes}


def _quote_failure(q: QuoteOut, texts: dict[str, str]) -> str | None:
    """Why the re-check fails a quote (None: valid). Length rules, then QUOTE_MATCHER."""
    text = texts.get(q.passage_id)
    if text is None:
        return "passage not in the judge context"
    return quote_failure_reason(q.quote, text, QUOTE_MATCHER)


def check_quote_match(assessment: NoveltyAssessment, context: JudgeContext) -> list[CriticFinding]:
    """Q1 to Q3: re-check every quote of assessment.judgement against its passage text in
    `context` with quote_check.quote_failure_reason (QUOTE_MATCHER for the verbatim part).
    All target "assessment" (never route; shown at Gate 2).

    Q1 (blocker, ref passage_id): a quote fails (shorter than 20 or longer than 500
    characters, or not verbatim; the reason is in the message). A passage not in the
    context fails too.
    Q2 (blocker): the verdict needs evidence and no valid quote is left, by the judge's
    failed_quotes (`assessment.verified`) or by the re-check.
    Q3 (warning, ref paper_id): a closest_work entry has no valid quote left.
    """
    texts = {p.passage_id: p.text for p in context.passages}
    dropped = _failed_pairs(assessment)
    findings: list[CriticFinding] = []
    any_valid = False
    for cw in assessment.judgement.closest_work:
        valid_here = False
        for q in cw.quotes:
            why = _quote_failure(q, texts)
            ok = why is None
            if not ok:
                findings.append(
                    _finding(
                        CheckName.QUOTE_MATCH,
                        "blocker",
                        "assessment",
                        f"Q1: a cited quote is invalid for passage {q.passage_id} ({why}).",
                        q.passage_id,
                    )
                )
            if ok and (q.passage_id, q.quote) not in dropped:
                valid_here = True
        any_valid = any_valid or valid_here
        if not valid_here:
            findings.append(
                _finding(
                    CheckName.QUOTE_MATCH,
                    "warning",
                    "assessment",
                    f"Q3: no verified quote is left for paper {cw.paper_id}.",
                    cw.paper_id,
                )
            )
    needs_evidence = assessment.judgement.verdict != Verdict.NO_PRIOR_WORK_FOUND
    if not assessment.verified or (needs_evidence and not any_valid):
        findings.append(
            _finding(
                CheckName.QUOTE_MATCH,
                "blocker",
                "assessment",
                "Q2: the verdict is UNVERIFIED, no cited quote could be matched to its source.",
                None,
            )
        )
    return findings


def check_baseline(design: ExperimentDesign) -> list[CriticFinding]:
    """B1, B2 (MIA) and B3 (SAE). Other templates and prose-only designs: no finding."""
    c = design.config
    out: list[CriticFinding] = []
    if isinstance(c, MIAGenLRAConfig):
        if not {"dcr", "domias"} & set(c.baselines):
            out.append(
                _finding(
                    CheckName.BASELINE,
                    "blocker",
                    "design",
                    "B1: add baseline dcr or domias; dcr_diff alone is not enough.",
                    "config.baselines",
                )
            )
        if len(c.baselines) < MIN_BASELINES_MIA:
            out.append(
                _finding(
                    CheckName.BASELINE,
                    "warning",
                    "design",
                    f"B2: use at least {MIN_BASELINES_MIA} baselines.",
                    "config.baselines",
                )
            )
    elif isinstance(c, SAEFeatureSuppressionConfig) and "random_suffix" not in c.baselines:
        out.append(
            _finding(
                CheckName.BASELINE,
                "blocker",
                "design",
                "B3: add baseline random_suffix; no_suffix alone does not control for "
                "the optimisation.",
                "config.baselines",
            )
        )
    return out


def check_seeds(design: ExperimentDesign) -> list[CriticFinding]:
    """S1: fewer than RECOMMENDED_SEEDS seeds."""
    c = design.config
    if c is None or len(c.seeds) >= RECOMMENDED_SEEDS:
        return []
    return [
        _finding(
            CheckName.SEEDS,
            "warning",
            "design",
            f"S1: use at least {RECOMMENDED_SEEDS} seeds (the config has {len(c.seeds)}).",
            "config.seeds",
        )
    ]


def _release_text(release: str) -> str:
    return release if _SAFE_RELEASE.fullmatch(release) else "the given release"


def check_sample_size(design: ExperimentDesign) -> list[CriticFinding]:
    """N2, N3 (MIA), N4 and N5 (SAE). N1 was dropped by Chris (D35)."""
    c = design.config
    out: list[CriticFinding] = []

    def add(severity: str, message: str, ref: str) -> None:
        out.append(_finding(CheckName.SAMPLE_SIZE, severity, "design", message, ref))

    if isinstance(c, MIAGenLRAConfig):
        if c.n_target_members != c.n_target_nonmembers:
            add(
                "warning", "N2: n_target_members and n_target_nonmembers should be equal.", "config"
            )
        if c.n_synthetic != c.n_members:
            add("warning", "N3: n_synthetic should equal n_members.", "config")
    elif isinstance(c, SAEFeatureSuppressionConfig):
        if c.n_prompts < MIN_SAE_PROMPTS:
            add("warning", f"N4: use at least {MIN_SAE_PROMPTS} prompts.", "config.n_prompts")
        d_sae = SAE_D_SAE.get(c.sae_release)
        if d_sae is None:
            # Pending Chris's decision on unknown releases (interim: warn, one-line change).
            add(
                "warning",
                f"N5: d_sae unknown for {_release_text(c.sae_release)}, feature ids not checked",
                "config.feature_ids",
            )
        elif any(i >= d_sae for i in c.feature_ids):
            add(
                "blocker",
                f"N5: every feature id must be below {d_sae} for this release.",
                "config.feature_ids",
            )
    return out


def check_budget(
    design: ExperimentDesign, cpu_hours_limit_local: float | None
) -> list[CriticFinding]:
    """C1 to C3. Prose-only designs skip. `cpu_hours_limit_local` comes from the coefficients
    the designer used; None (no coefficients) skips C2."""
    if design.config is None:
        return []
    est = design.estimate
    if est is None:
        return [
            _finding(
                CheckName.BUDGET,
                "warning",
                "design",
                "C1: no compute estimate, so the budget could not be checked.",
                None,
            )
        ]
    out: list[CriticFinding] = []
    if est.needs_gpu:
        out.append(
            _finding(
                CheckName.BUDGET,
                "warning",
                "design",
                "C3: this design needs a GPU; renting one is possible.",
                "estimate",
            )
        )
    elif cpu_hours_limit_local is not None and est.cpu_hours > cpu_hours_limit_local:
        out.append(
            _finding(
                CheckName.BUDGET,
                "blocker",
                "design",
                f"C2: estimated {est.cpu_hours:.1f} CPU hours exceed the local limit of "
                f"{cpu_hours_limit_local:g}; reduce n_members or epochs.",
                "estimate",
            )
        )
    return out


def check_template_runnable(design: ExperimentDesign) -> list[CriticFinding]:
    """T1 (stub template) and T2 (prose-only design); both warnings."""
    c = design.config
    if c is None:
        return [
            _finding(
                CheckName.TEMPLATE_RUNNABLE,
                "warning",
                "design",
                "T2: this topic has no experiment template, so the design is prose only.",
                "topic",
            )
        ]
    if not type(c).RUNNABLE:
        return [
            _finding(
                CheckName.TEMPLATE_RUNNABLE,
                "warning",
                "design",
                "T1: this template is a stub and cannot be run yet.",
                "template",
            )
        ]
    return []


def check_overclaiming(design: ExperimentDesign) -> list[CriticFinding]:
    """O1 and O2, deterministic (check OVERCLAIMING, origin "deterministic", blockers).
    ref is the DesignOut field as "design.<field>". The LLM item O3 is not implemented."""
    d = design.design
    out: list[CriticFinding] = []
    for name in OVERCLAIM_FIELDS_O1:
        text: str = getattr(d, name)
        hits = [p for p, rx in _PHRASE_RES.items() if rx.search(text)]
        if hits:
            quoted = ", ".join(f'"{p}"' for p in hits)
            out.append(
                _finding(
                    CheckName.OVERCLAIMING,
                    "blocker",
                    "design",
                    f"O1: {name} uses claim wording ({quoted}); describe the design, "
                    "not its novelty.",
                    f"design.{name}",
                )
            )
    for name in OVERCLAIM_FIELDS_O2:
        if _O2_RE.search(getattr(d, name)):
            out.append(
                _finding(
                    CheckName.OVERCLAIMING,
                    "blocker",
                    "design",
                    f"O2: {name} names {FORBIDDEN_CLAIM_METRIC}; it hinges on one score and "
                    "must not carry a claim.",
                    f"design.{name}",
                )
            )
    return out


DETERMINISTIC_CHECKS: dict[CheckName, Callable[..., list[CriticFinding]]] = {
    CheckName.QUOTE_MATCH: check_quote_match,
    CheckName.BASELINE: check_baseline,
    CheckName.SEEDS: check_seeds,
    CheckName.SAMPLE_SIZE: check_sample_size,
    CheckName.BUDGET: check_budget,
    CheckName.TEMPLATE_RUNNABLE: check_template_runnable,
}


def check_dimension_conflict(assessment: NoveltyAssessment) -> list[CriticFinding]:
    """J1 (warning, target "assessment"): the judgement's verdict and uncovered_dimension
    contradict each other (NoveltyOut.dimension_conflict, recomputed from the assessment) and
    the judge's single retry did not resolve it. The verdict is kept; Gate 2 shows the warning.
    There is no row for J1 in docs/critic-checks.md yet and CheckName has no member for it:
    it is reported under QUOTE_MATCH (evidence of the verdict), id "J1" in the message.
    """
    conflict = assessment.judgement.dimension_conflict()
    if conflict is None:
        return []
    return [
        _finding(
            CheckName.QUOTE_MATCH,
            "warning",
            "assessment",
            f"J1: the verdict and the uncovered dimension contradict each other ({conflict}).",
            None,
        )
    ]
