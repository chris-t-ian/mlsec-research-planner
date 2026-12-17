"""View model of the Experiment Card (pure: imports neither chainlit nor plotly).

``build_card(request)`` derives everything the card shows from one ``Gate2Request``. No LLM
output is interpreted: check statuses come from the applicability table below and from
``critic.findings`` / ``critic.overclaim_status`` (docs/critic-checks.md). Text fields hold
raw (unescaped) strings; escaping happens in ``card_markdown`` and never inside diagrams.
"""

from __future__ import annotations

import re
import types
from enum import StrEnum
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict
from pydantic.fields import FieldInfo

from mlsec_planner.contracts import (
    CheckName,
    CriticFinding,
    ExperimentConfigBase,
    Gate2Decision,
    Gate2Request,
    NoveltyAssessment,
    Verdict,
)

Status = Literal["pass", "warning", "blocker", "not_applicable", "not_run"]

_ROW_ID = re.compile(r"^([A-Z]\d):")

_SEVERITY_ORDER = {"pass": 0, "not_run": 1, "warning": 2, "blocker": 3}

# Applicability of check rows per template (docs/critic-checks.md; pinned by a test that
# parses the doc). Key None = prose-only design. Rows listed here are the rows of the doc.
ROWS: dict[str | None, dict[CheckName, tuple[str, ...]]] = {
    "mia_gen_lra": {
        CheckName.QUOTE_MATCH: ("Q1", "Q2", "Q3"),
        CheckName.BASELINE: ("B1", "B2"),
        CheckName.SEEDS: ("S1",),
        CheckName.SAMPLE_SIZE: ("N2", "N3"),
        CheckName.BUDGET: ("C1", "C2", "C3"),
        CheckName.TEMPLATE_RUNNABLE: ("T1",),
        CheckName.OVERCLAIMING: ("O1", "O2", "O3"),
    },
    "sae_feature_suppression": {
        CheckName.QUOTE_MATCH: ("Q1", "Q2", "Q3"),
        CheckName.BASELINE: ("B3",),
        CheckName.SEEDS: ("S1",),
        CheckName.SAMPLE_SIZE: ("N4", "N5"),
        CheckName.BUDGET: ("C1", "C2", "C3"),
        CheckName.TEMPLATE_RUNNABLE: ("T1",),
        CheckName.OVERCLAIMING: ("O1", "O2", "O3"),
    },
    "backdoor_poisoning": {
        CheckName.QUOTE_MATCH: ("Q1", "Q2", "Q3"),
        CheckName.SEEDS: ("S1",),
        CheckName.BUDGET: ("C1", "C2", "C3"),
        CheckName.TEMPLATE_RUNNABLE: ("T1",),
        CheckName.OVERCLAIMING: ("O1", "O2", "O3"),
    },
    None: {
        CheckName.QUOTE_MATCH: ("Q1", "Q2", "Q3"),
        CheckName.TEMPLATE_RUNNABLE: ("T2",),
        CheckName.OVERCLAIMING: ("O1", "O2", "O3"),
    },
}

# Bound rationales (Chris-owned): the per-field comments of MIAGenLRAConfig in contracts.py,
# copied as written (decision D3, 2026-12-14). Fields without a comment have no entry.
PARAM_NOTES: dict[str, dict[str, str]] = {
    "mia_gen_lra": {
        "n_members": "|T|, generator training set",
        "n_synthetic": "paper: |S| = |T|",
        "n_reference": "|R|, attacker's population data",
        "n_target_members": "paper: min(1000, |H|)",
        "n_target_nonmembers": "balanced with members in the paper",
        "k": "Gen-LRA neighbourhood size; paper default 10",
    },
}

# Config field -> rows that tag it in the parameter table. C1 (estimate missing) fires on every
# card and says nothing about a single parameter, so it is shown on the compute row only.
FIELD_CHECKS: dict[str, tuple[tuple[CheckName, tuple[str, ...]], ...]] = {
    "seeds": ((CheckName.SEEDS, ("S1",)),),
    "generator_epochs": ((CheckName.BUDGET, ("C2", "C3")),),
    "n_members": ((CheckName.BUDGET, ("C2", "C3")), (CheckName.SAMPLE_SIZE, ("N3",))),
    "n_synthetic": ((CheckName.SAMPLE_SIZE, ("N3",)),),
    "n_target_members": ((CheckName.SAMPLE_SIZE, ("N2",)),),
    "n_target_nonmembers": ((CheckName.SAMPLE_SIZE, ("N2",)),),
    "baselines": ((CheckName.BASELINE, ("B1", "B2")),),
}

STATUS_WORD: dict[str, str] = {
    "pass": "pass",
    "warning": "warn",
    "blocker": "block",
    "not_applicable": "n/a",
    "not_run": "not run",
}

BANNER_PLAN_ONLY = "Plan only. Template is not runnable, nothing was executed."
BANNER_NOT_EXECUTED = "Not executed. No results."
REVISE_UNAVAILABLE = "Sending it back to the designer is no longer possible."
BANNER_PROSE = "Prose design only."


# Plain labels for the Gate 1 topic literal. Unknown keys: underscores to spaces, first letter
# upper case (``topic_label``).
TOPIC_LABELS: dict[str, str] = {
    "membership_inference": "Membership inference",
    "differential_privacy": "Differential privacy",
    "model_inversion": "Model inversion",
    "data_extraction": "Data extraction",
    "prompt_injection": "Prompt injection",
    "other": "Other",
    "interpretability_robustness": "Interpretability robustness",
    "latent_monitors": "Latent monitors",
    "refusal_and_jailbreaks": "Refusals and jailbreaks",
    "steering": "Steering",
    "backdoors_hidden_objectives": "Backdoors and hidden objectives",
    "unlearning": "Unlearning",
    "mechinterp_foundations": "Mechanistic interpretability foundations",
}


def humanize(key: str) -> str:
    """Fallback label: underscores to spaces, first letter upper case."""
    text = key.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def topic_label(topic: str) -> str:
    return TOPIC_LABELS.get(topic) or humanize(topic)


# Plain labels for the card (typed values only; unknown keys fall back to ``humanize``).
TEMPLATE_LABELS: dict[str, str] = {
    "mia_gen_lra": "Gen-LRA membership inference",
    "sae_feature_suppression": "SAE feature suppression",
    "backdoor_poisoning": "Backdoor poisoning",
}
ATTACK_LABELS: dict[str, str] = {"gen_lra": "Gen-LRA"}
GENERATOR_LABELS: dict[str, str] = {"tvae": "TVAE", "ctgan": "CTGAN"}
DATASET_LABELS: dict[str, str] = {"adult": "Adult"}
CHECK_LABELS: dict[str, str] = {
    "quote_match": "Quotes",
    "baseline": "Baselines",
    "seeds": "Seeds",
    "sample_size": "Sample size",
    "budget": "Budget",
    "template_runnable": "Template",
    "overclaiming": "Overclaiming",
    "overclaiming_det": "Overclaiming (rules)",
    "overclaiming_llm": "Overclaiming (model check)",
}
PARAM_LABELS: dict[str, dict[str, str]] = {
    "mia_gen_lra": {
        "generator": "Generator model",
        "generator_epochs": "Generator training epochs",
        "n_members": "Training records |T|",
        "n_synthetic": "Synthetic records |S|",
        "n_reference": "Reference records |R|",
        "n_target_members": "Evaluated members",
        "n_target_nonmembers": "Evaluated non-members",
        "k": "Gen-LRA neighbourhood size k",
        "baselines": "Baseline attacks",
        "metrics": "Primary metrics",
        "secondary_metrics": "Secondary metrics",
        "seeds": "Random seeds",
        "template": "Template",
        "dataset": "Dataset",
        "attack": "Attack",
    },
}
# Fields that are not parameters in the user view: the id is a technical detail, the
# hypothesis is the lead of the card.
META_FIELDS = frozenset({"experiment_id", "hypothesis"})


def check_label(key: str) -> str:
    return CHECK_LABELS.get(key) or humanize(key)


def _label(mapping: dict[str, str], key: str) -> str:
    return mapping.get(key) or humanize(key)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class FindingView(_Frozen):
    row_id: str | None
    check: str
    origin: str
    severity: str
    target: str
    message: str
    ref: str | None


class CheckRow(_Frozen):
    key: str  # check name, "overclaiming_det" or "overclaiming_llm"
    label: str
    status: Status
    detail: str | None = None  # e.g. "not run: failed"
    row_ids: tuple[str, ...] = ()
    plain_label: str = ""  # user view: no row ids


class ParamRow(_Frozen):
    name: str
    label: str
    group: Literal["designer", "fixed", "meta"]
    value: str
    bound: str  # developer view: schema bound including a regex pattern
    range_text: str  # user view: allowed range in words, never a regex
    set_by: str
    rationale: str
    check: str  # e.g. "warn · N3", or ""
    check_plain: str = ""  # user view, e.g. "warn · sample size"


class ComputeRow(_Frozen):
    estimated: bool
    cpu_hours: float | None
    runnable_locally: bool | None
    basis: str | None
    warnings: tuple[str, ...]
    check: str = ""  # tag of C1 (estimate missing), e.g. "warn · C1"
    check_plain: str = ""  # user view, e.g. "warn · budget"


class QuoteView(_Frozen):
    passage_id: str
    text: str
    verified: bool


class EvidenceView(_Frozen):
    paper_id: str
    overlap: str
    difference: str
    quotes: tuple[QuoteView, ...]


class Counts(_Frozen):
    passed: int
    warnings: int
    blockers: int


class ActionKind(StrEnum):
    APPROVE = "approve"
    REVISE = "revise"
    STOP = "stop"


class ExperimentCard(_Frozen):
    error: str | None
    breadcrumb: str  # user view: "Experiment plan", "Revision 1 of 2" only when revision > 0
    technical_breadcrumb: str  # developer view: template, revision, gate
    revision: int
    title: str
    lead: str | None
    verdict_line: str
    design_anyway: bool
    quote_blockers: tuple[FindingView, ...]
    counts: Counts
    run_grid: str | None
    banner: str
    template: str | None
    checks: tuple[CheckRow, ...]
    findings: tuple[FindingView, ...]
    params: tuple[ParamRow, ...]
    compute: ComputeRow | None
    template_notice: str | None  # stub / prose-only: no diagram and table
    rationale: str
    expected_outcome: str
    falsified_if: str
    threats_to_validity: tuple[str, ...]
    evidence: tuple[EvidenceView, ...]
    revisions_left: int
    revise_note: str | None  # shown when the revise action is not offered
    actions: tuple[ActionKind, ...]
    # Row-level statuses used by the diagram tags: row id -> status. Findings without a row id
    # of a check are folded into ``check_status``.
    row_status: dict[str, Status]
    check_status: dict[str, Status]
    # Config values for the diagram (typed), None without a config.
    config: ExperimentConfigBase | None = None

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)


# --------------------------------------------------------------------------- findings


def finding_view(f: CriticFinding) -> FindingView:
    m = _ROW_ID.match(f.message)
    return FindingView(
        row_id=m.group(1) if m else None,
        check=f.check.value,
        origin=f.origin,
        severity=f.severity,
        target=f.target,
        message=f.message,
        ref=f.ref,
    )


def _worst(statuses: list[Status]) -> Status:
    if not statuses:
        return "pass"
    return max(statuses, key=lambda s: _SEVERITY_ORDER.get(s, 0))


def _finding_status(fs: list[FindingView]) -> Status:
    if any(f.severity == "blocker" for f in fs):
        return "blocker"
    if fs:
        return "warning"
    return "pass"


def _rows_for(template: str | None) -> dict[CheckName, tuple[str, ...]]:
    return ROWS[template]


def _has_config_checks(card_has_config: bool, check: CheckName) -> bool:
    return card_has_config or check not in {
        CheckName.BASELINE,
        CheckName.SEEDS,
        CheckName.SAMPLE_SIZE,
        CheckName.BUDGET,
    }


def derive_checks(
    template: str | None,
    has_config: bool,
    findings: list[FindingView],
    overclaim_status: str,
) -> tuple[list[CheckRow], dict[str, Status], dict[str, Status]]:
    """One row per check (overclaiming split in deterministic and LLM part), plus the status
    per row id and per check name. See base spec section 4."""
    table = _rows_for(template)
    rows: list[CheckRow] = []
    row_status: dict[str, Status] = {}
    check_status: dict[str, Status] = {}

    def by_check(check: CheckName, origin: str | None = None) -> list[FindingView]:
        return [
            f for f in findings if f.check == check.value and (origin is None or f.origin == origin)
        ]

    for check in CheckName:
        ids = table.get(check)
        applicable = ids is not None and _has_config_checks(has_config, check)
        if check is CheckName.OVERCLAIMING:
            if not applicable:
                continue  # overclaiming is applicable for every template
            det = by_check(check, "deterministic")
            det_status = _finding_status(det)
            rows.append(
                CheckRow(
                    key="overclaiming_det",
                    label="overclaiming (O1, O2)",
                    plain_label=check_label("overclaiming_det"),
                    status=det_status,
                    row_ids=("O1", "O2"),
                )
            )
            llm = by_check(check, "llm")
            if overclaim_status == "ok":
                llm_status: Status = _finding_status(llm)
                detail = None
            else:
                llm_status = "not_run"
                detail = f"not run: {overclaim_status}"
            rows.append(
                CheckRow(
                    key="overclaiming_llm",
                    label="overclaiming (O3)",
                    plain_label=check_label("overclaiming_llm"),
                    status=llm_status,
                    detail=detail,
                    row_ids=("O3",),
                )
            )
            check_status[check.value] = _worst([det_status, llm_status])
            for rid in ("O1", "O2"):
                row_status[rid] = _finding_status([f for f in det if f.row_id == rid])
            row_status["O3"] = llm_status
            continue
        if not applicable:
            rows.append(
                CheckRow(
                    key=check.value,
                    label=check.value,
                    plain_label=check_label(check.value),
                    status="not_applicable",
                    row_ids=(),
                )
            )
            check_status[check.value] = "not_applicable"
            continue
        assert ids is not None
        fs = by_check(check)
        status = _finding_status(fs)
        rows.append(
            CheckRow(
                key=check.value,
                label=check.value,
                plain_label=check_label(check.value),
                status=status,
                row_ids=ids,
            )
        )
        check_status[check.value] = status
        for rid in ids:
            row_status[rid] = _finding_status([f for f in fs if f.row_id == rid])
    return rows, row_status, check_status


def node_status(
    card: ExperimentCard, check: CheckName, row_ids: tuple[str, ...]
) -> tuple[Status, str]:
    """Worst status among the mapped rows and the tag label (row ids or check name)."""
    if card.check_status.get(check.value, "not_applicable") == "not_applicable":
        return "not_applicable", check.value
    statuses = [card.row_status.get(r, "pass") for r in row_ids]
    # findings of this check without a row id never get lost: they count for every node
    unplaced = [
        f
        for f in card.findings
        if f.check == check.value and (f.row_id is None or f.row_id not in card.row_status)
    ]
    worst = _worst(statuses + ([_finding_status(list(unplaced))] if unplaced else []))
    if worst == "pass":
        return worst, check.value
    ids = [r for r in row_ids if card.row_status.get(r) == worst]
    return worst, ",".join(ids) if ids else check.value


# --------------------------------------------------------------------------- parameter table


def _unwrap(annotation: Any) -> Any:
    origin = get_origin(annotation)
    if origin is Annotated:
        return _unwrap(get_args(annotation)[0])
    if origin in (Union, types.UnionType):
        args = [a for a in get_args(annotation) if a is not type(None)]
        return _unwrap(args[0]) if len(args) == 1 else annotation
    return annotation


def _literal_options(annotation: Any) -> list[Any] | None:
    ann = _unwrap(annotation)
    if get_origin(ann) is Literal:
        return list(get_args(ann))
    if get_origin(ann) is list:
        inner = get_args(ann)
        if inner:
            return _literal_options(inner[0])
    return None


def schema_bound(info: FieldInfo) -> str:
    """Bound text derived from field metadata: ge/le, min/max length, pattern, Literal options."""
    parts: list[str] = []
    ge = le = None
    min_len = max_len = None
    pattern = None
    for meta in info.metadata:
        ge = getattr(meta, "ge", ge)
        le = getattr(meta, "le", le)
        gt = getattr(meta, "gt", None)
        lt = getattr(meta, "lt", None)
        if gt is not None:
            ge = None
            parts.append(f"> {gt}")
        if lt is not None:
            le = None
            parts.append(f"< {lt}")
        min_len = getattr(meta, "min_length", min_len)
        max_len = getattr(meta, "max_length", max_len)
        pattern = getattr(meta, "pattern", pattern)
    if ge is not None and le is not None:
        parts.append(f"{ge:,} to {le:,}" if isinstance(ge, int) else f"{ge} to {le}")
    elif ge is not None:
        parts.append(f">= {ge}")
    elif le is not None:
        parts.append(f"<= {le}")
    if min_len is not None and max_len is not None:
        parts.append(f"length {min_len} to {max_len}")
    elif min_len is not None:
        parts.append(f"length >= {min_len}")
    elif max_len is not None:
        parts.append(f"length <= {max_len}")
    if pattern is not None:
        parts.append(f"pattern {pattern}")
    options = _literal_options(info.annotation)
    if options is not None:
        parts.append("one of " + ", ".join(str(o) for o in options))
    return "; ".join(parts)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def plural(n: int, word: str) -> str:
    """ "1 warning", "0 warnings", "2 warnings" (regular nouns)."""
    return _plural(n, word)


def times(n: int) -> str:
    """ "1 more time", "2 more times"."""
    return f"{n} more {'time' if n == 1 else 'times'}"


def range_in_words(info: FieldInfo) -> str:
    """Allowed range in words from the field metadata: "10 to 2,000", "one of: tvae, ctgan",
    "at least 3 values". A regex pattern is never part of it."""
    ge = le = gt = lt = min_len = max_len = None
    for meta in info.metadata:
        ge = getattr(meta, "ge", ge)
        le = getattr(meta, "le", le)
        gt = getattr(meta, "gt", gt)
        lt = getattr(meta, "lt", lt)
        min_len = getattr(meta, "min_length", min_len)
        max_len = getattr(meta, "max_length", max_len)

    def num(x: Any) -> str:
        return f"{x:,}" if isinstance(x, int) else str(x)

    parts: list[str] = []
    if ge is not None and le is not None:
        parts.append(f"{num(ge)} to {num(le)}")
    elif ge is not None:
        parts.append(f"at least {num(ge)}")
    elif le is not None:
        parts.append(f"at most {num(le)}")
    if gt is not None:
        parts.append(f"more than {num(gt)}")
    if lt is not None:
        parts.append(f"less than {num(lt)}")
    if min_len is not None and max_len is not None:
        parts.append(f"{min_len} to {_plural(max_len, 'value')}")
    elif min_len is not None:
        parts.append(f"at least {_plural(min_len, 'value')}")
    elif max_len is not None:
        parts.append(f"at most {_plural(max_len, 'value')}")
    options = _literal_options(info.annotation)
    if options is not None:
        listed = ", ".join(str(o) for o in options)
        is_list = get_origin(_unwrap(info.annotation)) is list
        parts.append(("each one of: " if is_list else "one of: ") + listed)
    return "; ".join(parts)


def _value_text(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) if value else "(none)"
    return str(value)


def _tag(status: Status, ids: str) -> str:
    return f"{STATUS_WORD[status]} · {ids}"


def _field_tag(
    mapped: tuple[tuple[CheckName, tuple[str, ...]], ...], ctx: dict[str, Any], plain: bool = False
) -> str:
    """Tag text of one parameter: worst mapped row, or "pass · <checks>". ``plain`` names the
    checks instead of the row ids (user view)."""
    mapped = tuple(m for m in mapped if ctx["check_status"].get(m[0].value) != "not_applicable")
    if not mapped:
        return ""
    row_ids = [r for _, ids in mapped for r in ids]
    worst = _worst([ctx["row_status"].get(r, "pass") for r in row_ids])
    if worst == "pass":
        names = list(dict.fromkeys(c.value for c, _ in mapped))
        return _tag("pass", ", ".join(check_label(n).lower() if plain else n for n in names))
    if plain:
        hit = [c.value for c, ids in mapped if any(ctx["row_status"].get(r) == worst for r in ids)]
        return _tag(worst, ", ".join(dict.fromkeys(check_label(n).lower() for n in hit)))
    return _tag(worst, ",".join(r for r in row_ids if ctx["row_status"].get(r) == worst))


def param_rows(config: ExperimentConfigBase, findings_card: dict[str, Any]) -> tuple[ParamRow, ...]:
    """One row per config field, iterating ``model_fields`` (no hand-written row list)."""
    cls = type(config)
    template = getattr(config, "template", "")
    notes = PARAM_NOTES.get(template, {})
    labels = PARAM_LABELS.get(template, {})
    rows: list[ParamRow] = []
    for name, info in cls.model_fields.items():
        mapped = FIELD_CHECKS.get(name, ())
        group: Literal["designer", "fixed", "meta"] = (
            "meta" if name in META_FIELDS else "fixed" if name in cls.FIXED_FIELDS else "designer"
        )
        rows.append(
            ParamRow(
                name=name,
                label=_label(labels, name),
                group=group,
                value=_value_text(getattr(config, name)),
                bound=schema_bound(info),
                range_text=range_in_words(info),
                set_by="code" if name in cls.FIXED_FIELDS else "designer (LLM), schema-validated",
                rationale=notes.get(name, ""),
                check=_field_tag(mapped, findings_card),
                check_plain=_field_tag(mapped, findings_card, plain=True),
            )
        )
    return tuple(rows)


# --------------------------------------------------------------------------- build


def evidence_views(assessment: NoveltyAssessment) -> tuple[EvidenceView, ...]:
    failed = {(q.passage_id, q.quote) for q in assessment.failed_quotes}
    out: list[EvidenceView] = []
    for cw in assessment.judgement.closest_work:
        out.append(
            EvidenceView(
                paper_id=cw.paper_id,
                overlap=cw.overlap,
                difference=cw.difference,
                quotes=tuple(
                    QuoteView(
                        passage_id=q.passage_id,
                        text=q.quote,
                        verified=(q.passage_id, q.quote) not in failed,
                    )
                    for q in cw.quotes
                ),
            )
        )
    return tuple(out)


def card_title(config: ExperimentConfigBase) -> str:
    """Title from typed config values and label maps only (never from free text)."""
    template = getattr(config, "template", "")
    if template == "mia_gen_lra":
        attack = _label(ATTACK_LABELS, str(getattr(config, "attack", "")))
        generator = _label(GENERATOR_LABELS, str(getattr(config, "generator", "")))
        dataset = _label(DATASET_LABELS, str(getattr(config, "dataset", "")))
        return f"{attack} membership inference on {generator} synthetic data ({dataset})"
    return _label(TEMPLATE_LABELS, str(template))


def breadcrumb_text(revision: int, revisions_left: int) -> str:
    if revision > 0:
        return f"Experiment plan · Revision {revision} of {revision + revisions_left}"
    return "Experiment plan"


def build_card(request: Gate2Request) -> ExperimentCard:
    design = request.design
    config = design.config
    template = design.template
    views = [finding_view(f) for f in request.critic.findings]
    rows, row_status, check_status = derive_checks(
        template, config is not None, views, request.critic.overclaim_status
    )

    counts = Counts(
        passed=sum(1 for r in rows if r.status == "pass"),
        warnings=sum(1 for f in views if f.severity == "warning"),
        blockers=sum(1 for f in views if f.severity == "blocker"),
    )

    if config is None:
        banner = BANNER_PROSE
        title = "Experiment design (no template)"
        lead = None
        run_grid = None
        breadcrumb_template = "prose-only"
    else:
        banner = BANNER_NOT_EXECUTED if type(config).RUNNABLE else BANNER_PLAN_ONLY
        title = card_title(config)
        lead = config.hypothesis
        n = len(config.seeds)
        run_grid = f"{n} seeds x 1 generator = {n} runs" if template == "mia_gen_lra" else None
        breadcrumb_template = template or "prose-only"

    verdict = request.assessment.judgement.verdict
    is_mia = template == "mia_gen_lra"
    notice: str | None = None
    if config is None:
        notice = (
            "Prose-only design: no template exists for this topic, so there is no config, "
            "diagram or parameter table."
        )
    elif not is_mia:
        notice = (
            "This template is a stub (schema only): no pipeline diagram or parameter "
            "table in this version."
        )

    params: tuple[ParamRow, ...] = ()
    compute: ComputeRow | None = None
    if config is not None and is_mia:
        params = param_rows(
            config,
            {
                "check_status": check_status,
                "row_status": row_status,
                "table": _rows_for(template),
            },
        )
        c1_ctx = {"check_status": check_status, "row_status": row_status}
        c1 = _field_tag(((CheckName.BUDGET, ("C1",)),), c1_ctx)
        c1_plain = _field_tag(((CheckName.BUDGET, ("C1",)),), c1_ctx, plain=True)
        est = design.estimate
        if est is None or not type(config).RUNNABLE:
            compute = ComputeRow(
                estimated=False,
                cpu_hours=None,
                runnable_locally=None,
                basis=est.basis if est is not None else None,
                warnings=tuple(est.warnings) if est is not None else (),
                check=c1,
                check_plain=c1_plain,
            )
        else:
            compute = ComputeRow(
                estimated=True,
                cpu_hours=est.cpu_hours,
                runnable_locally=est.runnable_locally,
                basis=est.basis,
                warnings=tuple(est.warnings),
                check=c1,
                check_plain=c1_plain,
            )

    actions = [ActionKind.APPROVE]
    if request.revisions_left > 0:
        actions.append(ActionKind.REVISE)
    actions.append(ActionKind.STOP)

    return ExperimentCard(
        error=request.error,
        breadcrumb=breadcrumb_text(design.revision, request.revisions_left),
        technical_breadcrumb=f"{breadcrumb_template} · revision {design.revision} · Gate 2",
        revision=design.revision,
        title=title,
        lead=lead,
        verdict_line=request.assessment.label,
        design_anyway=verdict == Verdict.ALREADY_DONE,
        quote_blockers=tuple(
            f for f in views if f.target == "assessment" and f.check == "quote_match"
        ),
        counts=counts,
        run_grid=run_grid,
        banner=banner,
        template=template,
        checks=tuple(rows),
        findings=tuple(views),
        params=params,
        compute=compute,
        template_notice=notice,
        rationale=design.design.rationale,
        expected_outcome=design.design.expected_outcome,
        falsified_if=design.design.falsified_if,
        threats_to_validity=tuple(design.design.threats_to_validity),
        evidence=evidence_views(request.assessment),
        revisions_left=request.revisions_left,
        revise_note=REVISE_UNAVAILABLE if request.revisions_left == 0 else None,
        actions=tuple(actions),
        row_status=row_status,
        check_status=check_status,
        config=config,
    )


# --------------------------------------------------------------------------- Gate 2 actions


def decision_for(action: str, feedback: str | None, revisions_left: int) -> Gate2Decision:
    """Build the resume value. Raises ValueError for a revise without feedback or without
    revisions left; never returns None (LangGraph 1.2.24 crashes on a None resume)."""
    if action == ActionKind.REVISE and revisions_left <= 0:
        raise ValueError("no revisions left")
    text = (feedback or "").strip() or None
    return Gate2Decision(
        action=action,  # type: ignore[arg-type]
        feedback=text if action == ActionKind.REVISE else None,
    )
