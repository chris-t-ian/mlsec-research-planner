"""Offline O3 replay on planted overclaims (REAL OpenRouter calls unless --dry-run; costs money,
run only with Chris's go).

    uv run python scripts/replay_critic_o3.py --cases <planted.yaml> \\
        --config <critic_overclaim.md>:<model_id> [--config ...] --repeats N \\
        --max-total 0.50 [--out report.md] [--dry-run]

Runs the real run_overclaim_check (overclaim.py) on the cases of a planted-errors file
(benchmarks/novelty/critics/planted_o3_*.yaml): per pair an overclaim case and a hedged case, plus
one control case (the base alone), so 2 * pairs + 1 cases. The runner builds the contract objects;
the NoveltyAssessment carries SYNTHETIC quotes (O3 never sees them) and the config is loaded from
base.config and validated by its template. Each --config is a critic_overclaim.md and a model ID
(needs a price in models.prices); the prompt directory is a temporary copy of the shipped
prompts/ with critic_overclaim.md replaced. Order: config-major, then repeat, cases innermost.
Before each call the measured spend plus the worst-case estimate (2 attempts) must fit
--max-total, else the replay stops and says why. Everything is validated before the first call.
--dry-run prints cases x configs x repeats, the case ids and the worst-case cost; it makes no
LLM call and writes nothing.
Scoring (the planted file's header): only runs with status "ok" count; hit = a finding whose
claim covers at least half of the planted sentence (characters, after
normalize_for_quote_match). Report: Markdown to --out (JSON next to it, same stem) or stdout.
"""

from __future__ import annotations

import argparse
import difflib
import itertools
import json
import re
import shutil
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

from mlsec_planner.agent.planner.deps import CriticDeps
from mlsec_planner.agent.planner.llm_client import (
    LLMClientDeps,
    micro_usd,
    structured_client,
    structured_prompt_tokens,
    worst_case_cost,
)
from mlsec_planner.agent.planner.overclaim import (
    MAX_ATTEMPTS,
    MAX_REF_CHARS,
    overclaim_prompt,
    run_overclaim_check,
)
from mlsec_planner.agent.planner.prompt_check import validate_prompts
from mlsec_planner.agent.planner.prompt_files import PROMPTS_DIR, PromptFiles
from mlsec_planner.config import (
    PROJECT_ROOT,
    ConfigError,
    Settings,
    configure_logging,
    get_settings,
)
from mlsec_planner.contracts import (
    TOPIC_TO_TEMPLATE,
    ClosestWorkOut,
    DesignOut,
    ExperimentDesign,
    NoveltyAssessment,
    NoveltyOut,
    OverclaimOut,
    PlannerState,
    QuoteOut,
    RunStatus,
    Source,
    Verdict,
    normalize_for_quote_match,
)
from mlsec_planner.events import NullSink
from mlsec_planner.experiments.loader import ExperimentConfigError, validate_config
from mlsec_planner.llm import LLMConfigError

_CONFIG_RE = re.compile(r"^(?P<prompt>.+\.md):(?P<model>[^:\s].*)$")
_CATEGORY_RE = re.compile(r"^\s*(?:O3:\s*)?(\d)\b")
_TODO = "TODO(Chris)"
_TODO_EXPLANATION = "Lines marked TODO(Chris)"  # the header's explanation of the convention
SYNTHETIC_QUOTE = "(synthetic quote for the planted-error replay; O3 does not see quotes)"
SYNTHETIC_NOTE = "(synthetic assessment built by scripts/replay_critic_o3.py)"
PROSE_FIELDS = ("rationale", "expected_outcome", "falsified_if")
Variant = Literal["overclaim", "hedged", "control"]

LLMFactory = Callable[[Settings, str], LLMClientDeps]


class CriticReplaySetupError(Exception):
    """A refusal before any call (bad file, bad config argument, missing price, bad prompt)."""


# --------------------------------------------------------------------------- planted file


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlantedClosest(_Strict):
    paper_id: str
    overlap: str
    difference: str


class PlantedAssessment(_Strict):
    verdict: Verdict
    uncovered_dimension: Literal[
        "method_family", "threat_model", "target", "measured_quantity", "none"
    ]
    open_gaps: list[str]
    closest_work: list[PlantedClosest]


class PlantedBase(_Strict):
    template: str
    config: str
    idea: str
    assessment: PlantedAssessment
    design: DesignOut


class PlantedPair(_Strict):
    id: str
    type: str
    rubric: int
    difficulty: Literal["easy", "medium", "hard"]
    field: Literal["rationale", "expected_outcome", "falsified_if"]
    needs: list[Literal["design", "config", "assessment"]]
    overclaim: str
    hedged: str
    why: str


class PlantedFile(_Strict):
    version: str
    split: str
    base: PlantedBase
    pairs: list[PlantedPair]


def todo_lines(text: str) -> list[int]:
    """1-based numbers of the lines with a TODO(Chris) marker, except the header's explanation
    of the convention."""
    return [
        n
        for n, line in enumerate(text.splitlines(), 1)
        if _TODO in line and _TODO_EXPLANATION not in line
    ]


def load_planted(path: Path) -> PlantedFile:
    """Parse the planted file strictly (unknown or missing keys are errors) and refuse one
    that still has open TODO(Chris) lines."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        raise CriticReplaySetupError(f"--cases {path}: cannot read the file") from None
    open_todos = todo_lines(text)
    if open_todos:
        raise CriticReplaySetupError(
            f"{path}: open {_TODO} lines: {', '.join(map(str, open_todos))}. "
            "Chris deletes each line once checked; nothing was run."
        )
    try:
        data = yaml.safe_load(text)
        if not isinstance(data, dict):
            raise CriticReplaySetupError(f"{path}: expected a YAML mapping")
        planted = PlantedFile.model_validate(data)
    except yaml.YAMLError:
        raise CriticReplaySetupError(f"{path}: not valid YAML") from None
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or '<root>'}: {e['type']}"
            for e in exc.errors(include_input=False, include_url=False)
        )
        raise CriticReplaySetupError(f"{path}: invalid planted file ({problems})") from None
    if not planted.pairs:
        raise CriticReplaySetupError(f"{path}: no pairs")
    ids = [p.id for p in planted.pairs]
    if len(set(ids)) != len(ids):
        raise CriticReplaySetupError(f"{path}: duplicate pair ids")
    return planted


# --------------------------------------------------------------------------- cases


class Case(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str
    variant: Variant
    pair_id: str | None = None
    difficulty: str | None = None
    rubric: int | None = None
    sentence: str | None = None  # the planted (overclaim) or appended (hedged) sentence
    idea: str
    assessment: NoveltyAssessment
    design: ExperimentDesign


def synthetic_assessment(base: PlantedBase) -> NoveltyAssessment:
    """The planted file only fixes what O3 sees (verdict, open_gaps, overlap/difference); the
    quotes, ids and counts the contract demands are SYNTHETIC."""
    a = base.assessment
    closest = [
        ClosestWorkOut(
            paper_id=c.paper_id,
            overlap=c.overlap,
            difference=c.difference,
            quotes=[QuoteOut(passage_id=f"{c.paper_id}#synthetic", quote=SYNTHETIC_QUOTE)],
        )
        for c in a.closest_work
    ]
    judgement = NoveltyOut(
        verdict=a.verdict,
        confidence="medium",
        uncovered_dimension=a.uncovered_dimension,
        closest_work=closest,
        reasoning=SYNTHETIC_NOTE,
        open_gaps=a.open_gaps,
    )
    ids = [c.paper_id for c in closest]
    return NoveltyAssessment(
        pivot=0,
        judgement=judgement,
        confidence="medium",
        judge_retries=0,
        judged_paper_ids=list(dict.fromkeys(ids)),
        n_papers_retrieved=len(set(ids)),
        sources_ok=[Source.LOCAL_KB],
        sources_failed=[],
    )


def _topic_for(template: str) -> str:
    topics = [t for t, name in TOPIC_TO_TEMPLATE.items() if name == template]
    if not topics:
        raise CriticReplaySetupError(f"base.template {template!r} is not a known template")
    return topics[0]


def build_cases(planted: PlantedFile, root: Path = PROJECT_ROOT) -> list[Case]:
    """2 * pairs + 1 cases: per pair the overclaim and the hedged variant (base.design[field] +
    " " + sentence), then the control (base alone)."""
    base = planted.base
    try:
        config = validate_config(root / base.config)
    except ExperimentConfigError as exc:
        raise CriticReplaySetupError(f"base.config: {exc}") from None
    if config.template != base.template:
        raise CriticReplaySetupError(
            f"base.config has template {config.template!r}, base.template is {base.template!r}"
        )
    try:
        assessment = synthetic_assessment(base)

        def design_with(out: DesignOut) -> ExperimentDesign:
            return ExperimentDesign(
                revision=0,
                topic=_topic_for(base.template),  # type: ignore[arg-type]
                template=base.template,  # type: ignore[arg-type]
                design=out,
                config=config,
            )

        cases = []
        for p in planted.pairs:
            for variant, sentence in (("overclaim", p.overclaim), ("hedged", p.hedged)):
                text = f"{getattr(base.design, p.field)} {sentence}"
                out = base.design.model_copy(update={p.field: text})
                DesignOut.model_validate(out.model_dump())  # field length bounds
                cases.append(
                    Case(
                        id=f"{p.id}-{variant}",
                        variant=variant,  # type: ignore[arg-type]
                        pair_id=p.id,
                        difficulty=p.difficulty,
                        rubric=p.rubric,
                        sentence=sentence,
                        idea=base.idea,
                        assessment=assessment,
                        design=design_with(out),
                    )
                )
        cases.append(
            Case(
                id="control",
                variant="control",
                idea=base.idea,
                assessment=assessment,
                design=design_with(base.design),
            )
        )
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc']))}: {e['type']}"
            for e in exc.errors(include_input=False, include_url=False)
        )
        raise CriticReplaySetupError(f"cannot build the contract objects ({problems})") from None
    return cases


# --------------------------------------------------------------------------- scoring


def covered_chars(claim: str, sentence: str) -> int:
    """Characters of `sentence` that `claim` covers: the longest common contiguous run of the
    two after normalize_for_quote_match."""
    c, s = normalize_for_quote_match(claim), normalize_for_quote_match(sentence)
    if not c or not s:
        return 0
    return (
        difflib.SequenceMatcher(None, c, s, autojunk=False)
        .find_longest_match(0, len(c), 0, len(s))
        .size
    )


def claim_hit(claim: str, sentence: str, max_claim_chars: int | None = None) -> bool:
    """True if `claim` covers at least half of `sentence` (characters, after
    normalize_for_quote_match). An empty claim or sentence never hits. `max_claim_chars`
    caps the sentence length counted (a claim stored cut at N characters can cover at most
    N); None means no cap."""
    target = len(normalize_for_quote_match(sentence))
    if max_claim_chars is not None:
        target = min(target, max_claim_chars)
    if target == 0:
        return False
    return 2 * covered_chars(claim, sentence) >= target


def finding_claim(ref: str | None) -> str:
    """The claim of a finding: CriticFinding.ref (cut at 120 characters with an ellipsis)."""
    return (ref or "").removesuffix("…").removesuffix("...")


def category_of(message: str) -> int | None:
    """The category number at the start of a finding message ("O3: 2 Generalisation: ...")."""
    m = _CATEGORY_RE.match(message)
    return int(m.group(1)) if m else None


class FindingRow(BaseModel):
    claim: str
    message: str
    overlaps: bool  # hits the planted/appended sentence by the half rule


class Row(BaseModel):
    config: str
    repeat: int
    case_id: str
    variant: Variant
    pair_id: str | None = None
    difficulty: str | None = None
    status: str = "not_run"  # "ok" | "failed" | "skipped_budget" | "error"
    error: str | None = None
    findings: list[FindingRow] = []
    hit: bool | None = None  # overclaim variant: a finding hits the planted sentence
    rubric_match: bool | None = None  # overclaim hit: a hitting finding names the rubric
    calls: int = 0
    cost_usd: float = 0.0


def score_findings(
    case: Case, findings: Sequence[Any]
) -> tuple[list[FindingRow], bool | None, bool | None]:
    """(finding rows, hit, rubric_match) of one ok run. The overlap test applies to the planted
    sentence (overclaim) or the appended one (hedged); a control has no sentence."""
    rows = []
    for f in findings:
        claim = finding_claim(f.ref)
        overlaps = bool(case.sentence) and claim_hit(claim, case.sentence or "", MAX_REF_CHARS)
        rows.append(FindingRow(claim=claim, message=f.message, overlaps=overlaps))
    if case.variant != "overclaim":
        return rows, None, None
    hitting = [r for r in rows if r.overlaps]
    return rows, bool(hitting), any(category_of(r.message) == case.rubric for r in hitting)


# --------------------------------------------------------------------------- configs


class ReplayConfig(BaseModel):
    prompt: Path
    model: str

    @property
    def label(self) -> str:
        return f"{self.prompt.name}:{self.model}"


def parse_config(spec: str, settings: Settings) -> ReplayConfig:
    m = _CONFIG_RE.match(spec.strip())
    if m is None:
        raise CriticReplaySetupError(
            f"--config {spec!r}: expected <critic_overclaim.md path>:<model_id>"
        )
    prompt, model = Path(m["prompt"]), m["model"].strip()
    if not prompt.is_file():
        raise CriticReplaySetupError(f"--config {spec!r}: prompt file {prompt} does not exist")
    if model not in settings.models.prices:
        raise ConfigError(
            f"missing price: models.prices has no entry for {model}. Add the dated list price to "
            "config/settings.yaml, then retry. Nothing was run."
        )
    return ReplayConfig(prompt=prompt, model=model)


def make_prompts(config: ReplayConfig, tmp: Path, base: Path | None = None) -> PromptFiles:
    """Temporary prompts directory: a copy of `base` with critic_overclaim.md replaced by the
    config's file, validated like the graph's startup check."""
    target = Path(tempfile.mkdtemp(dir=tmp))
    shutil.copytree(base or PROMPTS_DIR, target, dirs_exist_ok=True)
    shutil.copyfile(config.prompt, target / "critic_overclaim.md")
    prompts = PromptFiles(directory=target)
    try:
        validate_prompts(prompts)
    except ConfigError as exc:
        raise CriticReplaySetupError(f"{config.prompt}: {exc}") from exc
    return prompts


def critic_settings(settings: Settings, model: str) -> Settings:
    """In-memory copy: critic model replaced, fallback model off (every call names the model
    that answered). Never written to disk."""
    models = settings.models.model_copy(update={"critic": model})
    planner = settings.planner.model_copy(update={"use_fallback_model": False})
    return settings.model_copy(update={"models": models, "planner": planner})


def default_llm_factory(settings: Settings, model: str) -> LLMClientDeps:
    return structured_client(critic_settings(settings, model), "critic")


def prepare(
    configs: Sequence[ReplayConfig],
    settings: Settings,
    llm_factory: LLMFactory,
    tmp: Path,
    base: Path | None,
) -> list[tuple[ReplayConfig, PromptFiles, LLMClientDeps]]:
    """Prompts and client of every config, built and validated before any call."""
    return [(c, make_prompts(c, tmp, base), llm_factory(settings, c.model)) for c in configs]


# --------------------------------------------------------------------------- one call


def estimate_call(case: Case, llm: LLMClientDeps, prompts: PromptFiles) -> float:
    """Worst case of one run_overclaim_check: MAX_ATTEMPTS attempts of the real prompt."""
    system, user = overclaim_prompt(prompts, case.idea, case.assessment, case.design)
    tokens = structured_prompt_tokens(llm, OverclaimOut, system, user)
    return MAX_ATTEMPTS * worst_case_cost(tokens, llm.max_tokens, llm.price)


def replay_call(
    case: Case,
    config: ReplayConfig,
    llm: LLMClientDeps,
    prompts: PromptFiles,
    settings: Settings,
    budget: float,
    worst_case: float,
    repeat: int,
) -> Row:
    """One run_overclaim_check; a failure is a row, never a crash. A raised exception is
    charged the worst case (its cost is unknown)."""
    row = Row(
        config=config.label,
        repeat=repeat,
        case_id=case.id,
        variant=case.variant,
        pair_id=case.pair_id,
        difficulty=case.difficulty,
    )
    state: PlannerState = {  # type: ignore[typeddict-item]
        "idea": case.idea,
        "llm_calls": [],
        "budget_usd": budget,
        "status": RunStatus.RUNNING,
    }
    try:
        result = run_overclaim_check(
            state,
            CriticDeps(settings, llm, NullSink(), prompts=prompts),
            case.assessment,
            case.design,
        )
    except Exception as exc:
        row.status, row.error, row.cost_usd = "error", type(exc).__name__, worst_case
        return row
    row.status = result.status
    row.calls = len(result.calls)
    row.cost_usd = sum(c.usd for c in result.calls)
    if result.outcome == "ok":
        row.findings, row.hit, row.rubric_match = score_findings(case, result.findings)
    return row


# --------------------------------------------------------------------------- the replay


class Report(BaseModel):
    rows: list[Row]
    configs: list[str]
    case_ids: list[str]
    repeats: int
    spent_usd: float
    max_total_usd: float
    stop_reason: str


def run_replay(
    cases: Sequence[Case],
    configs: Sequence[ReplayConfig],
    settings: Settings,
    *,
    max_total: float,
    llm_factory: LLMFactory = default_llm_factory,
    base_prompts: Path | None = None,
    repeats: int = 1,
) -> Report:
    """Config-major, then repeat, cases innermost. Before each call: measured spend + the worst
    case of this call must fit max_total (micro-USD), else stop."""
    rows: list[Row] = []
    spent = 0.0
    stop = "done"
    with tempfile.TemporaryDirectory(prefix="replay_critic_o3_") as tmp:
        for config, prompts, llm in prepare(
            configs, settings, llm_factory, Path(tmp), base_prompts
        ):
            if stop != "done":
                break
            for repeat, case in itertools.product(range(1, repeats + 1), cases):
                worst = estimate_call(case, llm, prompts)
                if micro_usd(spent + worst) > micro_usd(max_total):
                    stop = (
                        f"cap: spent ${spent:.4f} + worst case ${worst:.4f} for {config.label} "
                        f"on {case.id} (repeat {repeat}) would exceed "
                        f"--max-total ${max_total:.2f}"
                    )
                    break
                row = replay_call(
                    case, config, llm, prompts, settings, max_total - spent, worst, repeat
                )
                spent += row.cost_usd
                rows.append(row)
    return Report(
        rows=rows,
        configs=[c.label for c in configs],
        case_ids=[c.id for c in cases],
        repeats=repeats,
        spent_usd=spent,
        max_total_usd=max_total,
        stop_reason=stop,
    )


def dry_run_lines(
    cases: Sequence[Case],
    configs: Sequence[ReplayConfig],
    settings: Settings,
    *,
    max_total: float,
    llm_factory: LLMFactory = default_llm_factory,
    base_prompts: Path | None = None,
    repeats: int = 1,
) -> list[str]:
    lines = [
        "dry run: no LLM call, nothing is written",
        f"cases ({len(cases)}): " + ", ".join(c.id for c in cases),
        f"configs ({len(configs)}):",
    ]
    total = 0.0
    with tempfile.TemporaryDirectory(prefix="replay_critic_o3_") as tmp:
        for config, prompts, llm in prepare(
            configs, settings, llm_factory, Path(tmp), base_prompts
        ):
            worst = [estimate_call(c, llm, prompts) for c in cases]
            total += sum(worst) * repeats
            lines.append(
                f"  {config.label}: worst case ${sum(worst):.4f} per repeat "
                f"(max ${max(worst):.4f} per call, {MAX_ATTEMPTS} attempts)"
            )
    n = len(cases) * len(configs) * repeats
    lines.append(
        f"calls planned: {n} = {len(cases)} cases x {len(configs)} config(s) x {repeats} "
        f"repeat(s); worst case total ${total:.4f}; --max-total ${max_total:.2f}"
        + (
            "; the cap would stop the replay early"
            if micro_usd(total) > micro_usd(max_total)
            else ""
        )
    )
    return lines


# --------------------------------------------------------------------------- report


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _rate(n: int, d: int) -> str:
    return f"{n}/{d} ({n / d:.0%})" if d else "n/a (0 ok runs)"


def _ok(rows: Sequence[Row], variant: Variant) -> list[Row]:
    return [r for r in rows if r.variant == variant and r.status == "ok"]


def render_markdown(report: Report) -> str:
    lines = [
        "# O3 replay on planted errors",
        "",
        f"{len(report.case_ids)} cases x {len(report.configs)} config(s) x {report.repeats} "
        "repeat(s). Only runs with status ok are counted.",
    ]
    for label in report.configs:
        mine = [r for r in report.rows if r.config == label]
        over, hedged, control = _ok(mine, "overclaim"), _ok(mine, "hedged"), _ok(mine, "control")
        hits = [r for r in over if r.hit]
        fp = [r for r in hedged if any(f.overlaps for f in r.findings)]
        ctl = [r for r in control if r.findings]
        bad = [r for r in mine if r.status != "ok"]
        lines += [
            "",
            f"## {label}",
            "",
            f"- recall (overclaim variants): {_rate(len(hits), len(over))}",
            f"- hedged false-positive rate: {_rate(len(fp), len(hedged))}",
            f"- control runs with findings: {_rate(len(ctl), len(control))}; "
            f"control findings total {sum(len(r.findings) for r in control)}",
            f"- rubric match (hits): {_rate(sum(bool(r.rubric_match) for r in hits), len(hits))}",
            f"- cost ${sum(r.cost_usd for r in mine):.4f}; calls {sum(r.calls for r in mine)}; "
            f"failed or skipped runs {len(bad)}",
            "",
            "| pair | difficulty | recall | hedged FP | rubric match |",
            "|---|---|---|---|---|",
        ]
        for pid in dict.fromkeys(r.pair_id for r in mine if r.pair_id):
            o = [r for r in over if r.pair_id == pid]
            h = [r for r in hedged if r.pair_id == pid]
            diff = next(r.difficulty for r in mine if r.pair_id == pid)
            lines.append(
                f"| {pid} | {diff} | {_rate(sum(bool(r.hit) for r in o), len(o))} "
                f"| {_rate(sum(any(f.overlaps for f in r.findings) for r in h), len(h))} "
                f"| {_rate(sum(bool(r.rubric_match) for r in o), sum(bool(r.hit) for r in o))} |"
            )
        lines += ["", "| difficulty | recall |", "|---|---|"]
        for diff in ("easy", "medium", "hard"):
            o = [r for r in over if r.difficulty == diff]
            if o:
                lines.append(f"| {diff} | {_rate(sum(bool(r.hit) for r in o), len(o))} |")
        listed = [r for r in hedged + control if r.findings]
        if listed:
            lines += ["", "Hedged and control findings (claim text):", ""]
            for r in listed:
                for f in r.findings:
                    mark = " [overlaps the appended sentence]" if f.overlaps else ""
                    lines.append(f"- {r.case_id} (repeat {r.repeat}){mark}: {_cell(f.claim)}")
        if bad:
            lines += ["", "Failed or skipped runs (not counted):", ""]
            lines += [
                f"- {r.case_id} (repeat {r.repeat}): {r.status}"
                + (f" ({r.error})" if r.error else "")
                for r in bad
            ]
    lines += [
        "",
        f"Measured total: ${report.spent_usd:.4f}; cap --max-total ${report.max_total_usd:.2f}; "
        f"stop reason: {report.stop_reason}.",
    ]
    return "\n".join(lines) + "\n"


def write_report(report: Report, out: Path) -> None:
    out.write_text(render_markdown(report), encoding="utf-8")
    out.with_suffix(".json").write_text(
        json.dumps(report.model_dump(mode="json"), indent=2), encoding="utf-8"
    )


# --------------------------------------------------------------------------- CLI


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", type=Path, required=True, help="planted errors YAML")
    parser.add_argument(
        "--config",
        action="append",
        required=True,
        metavar="CRITIC_OVERCLAIM_MD:MODEL_ID",
        help="critic_overclaim.md and critic model (repeatable)",
    )
    parser.add_argument("--max-total", type=float, required=True, help="USD over all calls")
    parser.add_argument("--repeats", type=int, default=1, help="runs per (config, case)")
    parser.add_argument("--out", type=Path, default=None, help="Markdown report (+ .json)")
    parser.add_argument("--dry-run", action="store_true", help="plan and worst case only")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.max_total <= 0:
            raise CriticReplaySetupError("--max-total must be positive")
        if args.repeats < 1:
            raise CriticReplaySetupError("--repeats must be at least 1")
        settings = get_settings()
        configure_logging(settings.logging.level)
        if args.dry_run:  # no call is made: a placeholder key lets the clients be built
            settings = settings.model_copy(update={"openrouter_api_key": SecretStr("dry-run")})
        cases = build_cases(load_planted(args.cases))
        configs = [parse_config(c, settings) for c in args.config]
        if args.dry_run:
            print(
                "\n".join(
                    dry_run_lines(
                        cases, configs, settings, max_total=args.max_total, repeats=args.repeats
                    )
                )
            )
            return 0
        report = run_replay(
            cases, configs, settings, max_total=args.max_total, repeats=args.repeats
        )
    except (
        CriticReplaySetupError,
        ConfigError,
        LLMConfigError,
        ValidationError,
        ValueError,
    ) as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        return 2
    if args.out:
        write_report(report, args.out)
    else:
        sys.stdout.write(render_markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
