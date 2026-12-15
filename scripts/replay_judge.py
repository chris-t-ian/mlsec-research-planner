"""Offline judge replay: the judge node only, on stored judge contexts (REAL OpenRouter calls
unless --dry-run; costs money, run only with Chris's go).

    uv run python scripts/replay_judge.py \\
        --context runs/bakeoff/<ts>/<run>.checkpoints.sqlite [--context ...] \\
        --config <judge.md>:<model_id> [--config ...] --max-total 0.50 [--out report.md] [--dry-run]

Compares judge prompt versions and judge models on identical judge contexts without re-running
planner, workers or retrieval. Each --context is a run checkpoint database, opened READ-ONLY
(plans, literature, judge_context, idea of its latest checkpoint). Each --config is a judge.md
and a judge model ID (needs a price in models.prices); the prompt directory used is a temporary
copy of the shipped prompts/ with judge.md replaced. The real judge_node runs (same quote check
and same single retry with judge_retry.md as in the graph); no other node, no source call.
Order: config-major, contexts innermost. Before each call the measured spend plus the worst-case
judge phase estimate must fit --max-total, else the replay stops and says why.
--dry-run prints contexts x configs, the idea id per context and the worst-case cost; it makes no
LLM call and writes nothing.
Report: Markdown to --out (JSON next to it, same stem) or stdout.

--add-passages FILE (YAML, a list of {idea, paper, chunks}) appends chunks of the processed
files (data/processed/<paper>.jsonl) to the judge context of every --context whose idea is that
benchmark item, in memory only (the checkpoint stays read-only). The text reaches the judge
through the normal judge_prompt spotlighting. Added passages are not capped by
judge_max_passages_per_paper; the report marks quotes on them "added".
"""

from __future__ import annotations

import argparse
import itertools
import json
import re
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Callable, Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

from mlsec_planner.agent.planner.checkpoint import _make_serde
from mlsec_planner.agent.planner.deps import BudgetGuardDeps, JudgeDeps
from mlsec_planner.agent.planner.llm_client import LLMClientDeps, micro_usd, structured_client
from mlsec_planner.agent.planner.nodes import judge_node, phase_estimate_usd
from mlsec_planner.agent.planner.prompt_check import validate_prompts
from mlsec_planner.agent.planner.prompt_files import PROMPTS_DIR, PromptFiles
from mlsec_planner.agent.planner.quote_check import REASON_NOT_VERBATIM, quote_failure_reason
from mlsec_planner.benchmark.novelty import BenchmarkItem, load_benchmark
from mlsec_planner.config import (
    PROJECT_ROOT,
    ConfigError,
    Settings,
    configure_logging,
    get_settings,
)
from mlsec_planner.contracts import (
    JudgeContext,
    NoveltyAssessment,
    PaperRef,
    Passage,
    PlannerState,
    RunStatus,
    Source,
)
from mlsec_planner.events import NullSink
from mlsec_planner.llm import LLMConfigError

BENCHMARK = PROJECT_ROOT / "benchmarks" / "novelty" / "dev.yaml"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
MAX_PASSAGE_CHARS = 4000  # contracts.Passage.text max_length
MISSING = "(missing)"
_CONFIG_RE = re.compile(r"^(?P<prompt>.+\.md):(?P<model>[^:\s].*)$")
_UNCOVERED_RE = re.compile(
    r"(?:^|(?<=[.!?]\s))Uncovered dimension:[^\n]*?(?:[.!?](?=\s|$)|$)", re.M
)

LLMFactory = Callable[[Settings, str], LLMClientDeps]


class ReplaySetupError(Exception):
    """A refusal before any call (bad config argument, missing price, invalid prompt)."""


# --------------------------------------------------------------------------- contexts


class LoadedContext(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    path: Path
    idea: str
    idea_id: str | None
    acceptable: list[str] | None  # None: idea not in the benchmark
    state: dict[str, Any]
    added_ids: list[str] = []  # passages appended by --add-passages
    present_ids: list[str] = []  # requested, but already in the context
    paper_counts: dict[str, int] = {}  # passages per paper after adding (only when added to)


class SkippedContext(BaseModel):
    path: str
    reason: str


def _fold(text: str) -> str:
    return " ".join(text.split())


def match_item(idea: str, items: Sequence[BenchmarkItem]) -> BenchmarkItem | None:
    folded = _fold(idea)
    return next((i for i in items if _fold(i.idea) == folded), None)


def read_channel_values(path: Path) -> dict[str, Any] | str:
    """channel_values of the latest checkpoint of the database at `path`, opened read-only
    (sqlite URI mode=ro, no setup(): nothing is created or written), or the reason it cannot
    be read."""
    from langgraph.checkpoint.sqlite import SqliteSaver

    if not path.is_file():
        return "file not found"
    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, check_same_thread=False)) as conn:
            saver = SqliteSaver(conn, serde=_make_serde())
            saver.is_setup = True  # never run setup(): it issues PRAGMA / CREATE / ALTER
            latest = next(iter(saver.list(None, limit=1)), None)
    except Exception as exc:  # unreadable or not a checkpoint database
        return f"cannot read checkpoint ({type(exc).__name__})"
    if latest is None:
        return "no checkpoint in the database"
    values = latest.checkpoint.get("channel_values")
    return values if isinstance(values, dict) else "checkpoint has no channel values"


def load_context(path: Path, items: Sequence[BenchmarkItem]) -> LoadedContext | SkippedContext:
    values = read_channel_values(path)
    if isinstance(values, str):
        return SkippedContext(path=str(path), reason=values)
    if not values.get("plans"):
        return SkippedContext(path=str(path), reason="no plan in the checkpoint")
    if not isinstance(values.get("judge_context"), JudgeContext):
        return SkippedContext(path=str(path), reason="no judge_context in the checkpoint")
    idea = str(values.get("idea", ""))
    item = match_item(idea, items)
    return LoadedContext(
        path=path,
        idea=idea,
        idea_id=item.id if item else None,
        acceptable=[v.value for v in item.acceptable_verdicts] if item else None,
        state=values,
    )


# --------------------------------------------------------------------------- added passages


class AddSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idea: str
    paper: str
    chunks: list[str]


class AddedChunk(BaseModel):
    """One requested chunk, read from the processed file."""

    idea: str
    passage: Passage
    paper: PaperRef


def local_passage_id(chunk_id: str) -> str:
    """'2508.21146:5:0' -> 'arxiv:2508.21146#5:0' (the id the local KB source gives it; same
    as check_dev01_retrieval.chunk_passage_id)."""
    paper, _, rest = chunk_id.partition(":")
    return f"arxiv:{paper}#{rest}"


def load_add_passages(
    path: Path, items: Sequence[BenchmarkItem], processed_dir: Path = PROCESSED_DIR
) -> dict[str, list[AddedChunk]]:
    """The --add-passages file as passages per benchmark idea id. Every problem is a setup
    error (nothing was run): bad YAML, unknown key, unknown idea, missing processed file or
    chunk id, text over the contract maximum."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ReplaySetupError(
            f"--add-passages {path}: cannot read ({type(exc).__name__})"
        ) from exc
    if not isinstance(raw, list):
        raise ReplaySetupError(f"--add-passages {path}: expected a list of entries")
    known = {i.id for i in items}
    out: dict[str, list[AddedChunk]] = {}
    for n, entry in enumerate(raw, 1):
        try:
            spec = AddSpec.model_validate(entry)
        except ValidationError as exc:
            raise ReplaySetupError(f"--add-passages entry {n}: {exc.errors()[0]['msg']}") from exc
        if spec.idea not in known:
            raise ReplaySetupError(
                f"--add-passages entry {n}: idea {spec.idea!r} is not in the benchmark"
            )
        bare = spec.paper.removeprefix("arxiv:")
        file = processed_dir / f"{bare}.jsonl"
        if not file.is_file():
            raise ReplaySetupError(f"--add-passages entry {n}: no processed file for {spec.paper}")
        lines = [json.loads(x) for x in file.read_text(encoding="utf-8").splitlines() if x]
        by_id = {c["id"]: c for c in lines}
        first = lines[0] if lines else {}
        try:
            paper = PaperRef(
                paper_id=f"arxiv:{bare}",
                title=str(first.get("title") or bare),
                authors=[str(a) for a in first.get("authors") or []],
                year=first.get("year"),
                found_via=[Source.LOCAL_KB],
                in_local_kb=True,
            )
        except ValidationError as exc:
            raise ReplaySetupError(
                f"--add-passages entry {n}: paper {spec.paper}: {exc.errors()[0]['msg']}"
            ) from exc
        for cid in spec.chunks:
            chunk = by_id.get(cid)
            if chunk is None:
                raise ReplaySetupError(f"--add-passages entry {n}: chunk {cid} not in {file.name}")
            text = str(chunk.get("text", ""))
            if not text or len(text) > MAX_PASSAGE_CHARS:
                raise ReplaySetupError(
                    f"--add-passages entry {n}: chunk {cid} has {len(text)} characters "
                    f"(allowed 1..{MAX_PASSAGE_CHARS})"
                )
            passage = Passage(
                passage_id=local_passage_id(cid),
                paper_id=paper.paper_id,
                kind="chunk",
                text=text,
                section=chunk.get("section"),
                source=Source.LOCAL_KB,
                score=None,
            )
            out.setdefault(spec.idea, []).append(
                AddedChunk(idea=spec.idea, passage=passage, paper=paper)
            )
    return out


def add_passages(ctx: LoadedContext, added: dict[str, list[AddedChunk]]) -> LoadedContext:
    """Copy of `ctx` whose judge_context has the passages for its idea appended (after the
    existing ones; ids already present are skipped and listed). A missing paper is appended.
    In memory only; the per-paper cap of the judge context does not apply."""
    chunks = added.get(ctx.idea_id or "", [])
    if not chunks:
        return ctx
    base: JudgeContext = ctx.state["judge_context"]
    papers = list(base.papers)
    passages = list(base.passages)
    have = {p.passage_id for p in passages}
    new_ids: list[str] = []
    present: list[str] = []
    for c in chunks:
        pid = c.passage.passage_id
        if pid in have:
            present.append(pid)
            continue
        if all(p.paper_id != c.paper.paper_id for p in papers):
            papers.append(c.paper)
        passages.append(c.passage)
        have.add(pid)
        new_ids.append(pid)
    touched = {c.passage.paper_id for c in chunks}
    counts = {pid: sum(p.paper_id == pid for p in passages) for pid in sorted(touched)}
    state = dict(ctx.state) | {"judge_context": JudgeContext(papers=papers, passages=passages)}
    lit = state.get("literature")
    if lit is not None:  # NoveltyAssessment: judged papers cannot exceed retrieved papers
        known = {p.paper_id for p in lit.papers}
        extra = [p for p in papers if p.paper_id not in known]
        state["literature"] = lit.model_copy(update={"papers": [*lit.papers, *extra]})
    return ctx.model_copy(
        update={
            "state": state,
            "added_ids": new_ids,
            "present_ids": present,
            "paper_counts": counts,
        }
    )


def added_lines(ctx: LoadedContext) -> list[str]:
    """Dry-run lines: id, section and length of every added passage of a context."""
    if not (ctx.added_ids or ctx.present_ids):
        return []
    jc: JudgeContext = ctx.state["judge_context"]
    by_id = {p.passage_id: p for p in jc.passages}
    lines = [f"    added passages: {len(ctx.added_ids)}, already present: {len(ctx.present_ids)}"]
    for pid in ctx.added_ids:
        p = by_id[pid]
        lines.append(f"      {pid}  section: {p.section or '-'}  {len(p.text)} chars")
    lines += [f"      {pid}  already present" for pid in ctx.present_ids]
    lines.append(
        "    passages per paper after adding: "
        + ", ".join(f"{k}: {v}" for k, v in ctx.paper_counts.items())
    )
    return lines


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
        raise ReplaySetupError(f"--config {spec!r}: expected <judge.md path>:<model_id>")
    prompt, model = Path(m["prompt"]), m["model"].strip()
    if not prompt.is_file():
        raise ReplaySetupError(f"--config {spec!r}: prompt file {prompt} does not exist")
    if model not in settings.models.prices:
        raise ConfigError(
            f"missing price: models.prices has no entry for {model}. Add the dated list price to "
            "config/settings.yaml, then retry. Nothing was run."
        )
    return ReplayConfig(prompt=prompt, model=model)


def make_prompts(config: ReplayConfig, tmp: Path, base: Path | None = None) -> PromptFiles:
    """Temporary prompts directory: a copy of `base` with judge.md replaced by the config's
    file, validated like the graph's startup check."""
    target = Path(tempfile.mkdtemp(dir=tmp))
    shutil.copytree(base or PROMPTS_DIR, target, dirs_exist_ok=True)
    shutil.copyfile(config.prompt, target / "judge.md")
    prompts = PromptFiles(directory=target)
    try:
        validate_prompts(prompts)
    except ConfigError as exc:
        raise ReplaySetupError(f"{config.prompt}: {exc}") from exc
    return prompts


def judge_settings(settings: Settings, model: str) -> Settings:
    """In-memory copy: judge model replaced, fallback model off (every call names the model
    that answered). Never written to disk."""
    models = settings.models.model_copy(update={"judge": model})
    planner = settings.planner.model_copy(update={"use_fallback_model": False})
    return settings.model_copy(update={"models": models, "planner": planner})


def default_llm_factory(settings: Settings, model: str) -> LLMClientDeps:
    return structured_client(judge_settings(settings, model), "judge")


# --------------------------------------------------------------------------- one call


class Row(BaseModel):
    config: str
    context: str
    idea_id: str | None
    verdict: str | None = None
    acceptable: str = "n/a"  # "yes" | "no" | "n/a" (idea not in the benchmark / no verdict)
    repeat: int = 1  # 1-based
    uncovered: str = MISSING  # the reasoning sentence (parser); fallback for pre-1.0.5 records
    dimension: str | None = None  # NoveltyOut.uncovered_dimension (None: record without it)
    conflict: str | None = None  # dimension_conflict() text if it survived the retry
    quotes_verified: int = 0
    quotes_failed: int = 0
    quote_ids: list[str] = []  # passage id of every quote of the verdict (verified or not)
    added_cited: list[str] = []  # the quote_ids that are --add-passages passages
    failed_quote_reasons: list[str] = []
    judge_retries: int = 0
    status: str = "not_run"  # "ok" or the RunStatus / error kind of a failed call
    error: str | None = None
    cost_usd: float = 0.0


def uncovered_dimension(reasoning: str) -> str:
    """The sentence of the reasoning that starts with "Uncovered dimension:" (MISSING if none;
    a sentence ends at . ! ? followed by whitespace, or at the end of the line)."""
    m = _UNCOVERED_RE.search(reasoning)
    return m.group(0).strip() if m else MISSING


def dimension_of(judgement: Any) -> str | None:
    """`uncovered_dimension` of a NoveltyOut, or of the dict a pre-1.0.5 checkpoint yields
    (None when the record has no such field)."""
    value = (
        judgement.get("uncovered_dimension")
        if isinstance(judgement, dict)
        else getattr(judgement, "uncovered_dimension", None)
    )
    return str(value) if value is not None else None


def conflict_of(judgement: Any) -> str | None:
    """dimension_conflict() of a NoveltyOut; None for records that cannot have one."""
    check = getattr(judgement, "dimension_conflict", None)
    return check() if callable(check) else None


def shown_dimension(row: Row) -> str:
    """The report cell: the contract field, else the reasoning sentence of an old record."""
    return row.dimension or row.uncovered


def _quote_why(quote: str, text: str) -> str:
    """The graph's reason (quote_check.quote_failure_reason), worded for the report."""
    why = quote_failure_reason(quote, text)
    if why is None:
        return "failed"
    return (
        "quote not found verbatim in the passage" if why == REASON_NOT_VERBATIM else f"quote {why}"
    )


def failed_quote_reasons(assessment: NoveltyAssessment, context: JudgeContext) -> list[str]:
    texts = {p.passage_id: p.text for p in context.passages}
    out = []
    for q in assessment.failed_quotes:
        why = (
            "passage not in the judge context"
            if q.passage_id not in texts
            else _quote_why(q.quote, texts[q.passage_id])
        )
        out.append(f"{q.passage_id}: {why}")
    return out


def replay_state(ctx: LoadedContext, budget: float) -> PlannerState:
    """The stored state with llm_calls emptied, budget = remaining cap and nothing downstream
    of the judge."""
    state: dict[str, Any] = {
        k: v
        for k, v in ctx.state.items()
        if k not in {"assessment", "design", "critic", "gate2", "report", "errors"}
    }
    state.update(llm_calls=[], budget_usd=budget, status=RunStatus.RUNNING)
    return state  # type: ignore[return-value]


def prepare(
    configs: Sequence[ReplayConfig],
    settings: Settings,
    llm_factory: LLMFactory,
    tmp: Path,
    base: Path | None,
) -> list[tuple[ReplayConfig, PromptFiles, LLMClientDeps]]:
    """Prompts and client of every config, built and validated before any call is made, so a
    bad config fails before any spend."""
    return [(c, make_prompts(c, tmp, base), llm_factory(settings, c.model)) for c in configs]


def estimate_call(
    ctx: LoadedContext, llm: LLMClientDeps, prompts: PromptFiles, settings: Settings
) -> float:
    guard = BudgetGuardDeps(
        settings,
        NullSink(),
        worker_llm=None,  # type: ignore[arg-type]  # only the literature phase reads it
        judge_llm=llm,
        prompts=prompts,
    )
    return phase_estimate_usd(replay_state(ctx, 0.0), guard, "judge")


def replay_call(
    ctx: LoadedContext,
    config: ReplayConfig,
    llm: LLMClientDeps,
    prompts: PromptFiles,
    settings: Settings,
    budget: float,
    worst_case: float,
    repeat: int = 1,
) -> Row:
    """One judge_node run; a failure is a row, never a crash. A raised exception is charged
    the worst case (its cost is unknown)."""
    row = Row(config=config.label, context=ctx.path.name, idea_id=ctx.idea_id, repeat=repeat)
    try:
        update = judge_node(
            replay_state(ctx, budget),
            JudgeDeps(settings, llm, NullSink(), prompts=prompts),
        )
    except Exception as exc:
        row.status, row.error, row.cost_usd = "error", type(exc).__name__, worst_case
        return row
    row.cost_usd = sum(c.usd for c in update.get("llm_calls", []))
    assessment = update.get("assessment")
    if assessment is None:
        status = update.get("status", RunStatus.FAILED)
        row.status = row.error = str(getattr(status, "value", status))
        return row
    row.status = "ok" if update.get("status") is None else str(update["status"].value)
    verdict = assessment.judgement.verdict
    row.verdict = verdict.value
    if ctx.acceptable is not None:
        row.acceptable = "yes" if verdict.value in ctx.acceptable else "no"
    row.uncovered = uncovered_dimension(assessment.judgement.reasoning)
    row.dimension = dimension_of(assessment.judgement)
    row.conflict = conflict_of(assessment.judgement)
    total = sum(len(cw.quotes) for cw in assessment.judgement.closest_work)
    row.quotes_failed = len(assessment.failed_quotes)
    row.quotes_verified = total - row.quotes_failed
    row.quote_ids = [q.passage_id for cw in assessment.judgement.closest_work for q in cw.quotes]
    row.added_cited = [i for i in row.quote_ids if i in set(ctx.added_ids)]
    row.failed_quote_reasons = failed_quote_reasons(assessment, ctx.state["judge_context"])
    row.judge_retries = assessment.judge_retries
    return row


# --------------------------------------------------------------------------- the replay


class AddedReport(BaseModel):
    context: str
    added: list[str]
    already_present: list[str]
    passages_per_paper: dict[str, int]


class Report(BaseModel):
    rows: list[Row]
    added: list[AddedReport] = []
    skipped: list[SkippedContext]
    configs: list[str]
    spent_usd: float
    max_total_usd: float
    stop_reason: str


def run_replay(
    contexts: Sequence[LoadedContext],
    skipped: Sequence[SkippedContext],
    configs: Sequence[ReplayConfig],
    settings: Settings,
    *,
    max_total: float,
    llm_factory: LLMFactory = default_llm_factory,
    base_prompts: Path | None = None,
    repeats: int = 1,
) -> Report:
    """Config-major, then repeat, contexts innermost (each context runs `repeats` times per
    config). Before each call: measured spend + the worst-case
    judge phase estimate (this config's deps) must fit max_total (micro-USD), else stop."""
    rows: list[Row] = []
    spent = 0.0
    stop = "done"
    with tempfile.TemporaryDirectory(prefix="replay_judge_") as tmp:
        for config, prompts, llm in prepare(
            configs, settings, llm_factory, Path(tmp), base_prompts
        ):
            if stop != "done":
                break
            for repeat, ctx in itertools.product(range(1, repeats + 1), contexts):
                worst = estimate_call(ctx, llm, prompts, settings)
                if micro_usd(spent + worst) > micro_usd(max_total):
                    stop = (
                        f"cap: spent ${spent:.4f} + worst case ${worst:.4f} for {config.label} "
                        f"on {ctx.path.name} (repeat {repeat}) would exceed "
                        f"--max-total ${max_total:.2f}"
                    )
                    break
                row = replay_call(
                    ctx, config, llm, prompts, settings, max_total - spent, worst, repeat
                )
                spent += row.cost_usd
                rows.append(row)
    return Report(
        rows=rows,
        added=[
            AddedReport(
                context=c.path.name,
                added=c.added_ids,
                already_present=c.present_ids,
                passages_per_paper=c.paper_counts,
            )
            for c in contexts
            if c.added_ids or c.present_ids
        ],
        skipped=list(skipped),
        configs=[c.label for c in configs],
        spent_usd=spent,
        max_total_usd=max_total,
        stop_reason=stop,
    )


def dry_run_lines(
    contexts: Sequence[LoadedContext],
    skipped: Sequence[SkippedContext],
    configs: Sequence[ReplayConfig],
    settings: Settings,
    *,
    max_total: float,
    llm_factory: LLMFactory = default_llm_factory,
    base_prompts: Path | None = None,
    repeats: int = 1,
) -> list[str]:
    lines = ["dry run: no LLM call, nothing is written", f"contexts ({len(contexts)}):"]
    for c in contexts:
        lines.append(f"  {c.path}  idea: {c.idea_id or 'not in benchmark'}")
        lines += added_lines(c)
    lines += [f"  skipped: {s.path}: {s.reason}" for s in skipped]
    lines.append(f"configs ({len(configs)}):")
    total = 0.0
    with tempfile.TemporaryDirectory(prefix="replay_judge_") as tmp:
        for config, prompts, llm in prepare(
            configs, settings, llm_factory, Path(tmp), base_prompts
        ):
            lines.append(f"  {config.label}")
            for ctx in contexts:
                worst = estimate_call(ctx, llm, prompts, settings)
                total += worst * repeats
                lines.append(f"    {ctx.path.name}: worst case ${worst:.4f} (attempt + retry)")
    lines.append(
        f"calls planned: {len(contexts) * len(configs) * repeats} ({repeats} repeat(s)); "
        f"worst case total ${total:.4f}; "
        f"--max-total ${max_total:.2f}"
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


def render_markdown(report: Report) -> str:
    lines = [
        "# Judge replay",
        "",
        "| config | context | repeat | idea | verdict | acceptable | uncovered dimension "
        "| conflict after retry | quotes verified / failed | judge retries | status | cost USD |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in report.rows:
        failed = f"{r.quotes_verified} / {r.quotes_failed}"
        if r.failed_quote_reasons:
            failed += " (" + "; ".join(r.failed_quote_reasons) + ")"
        status = r.status if r.error in (None, r.status) else f"{r.status}: {r.error}"
        lines.append(
            f"| {_cell(r.config)} | {_cell(r.context)} | {r.repeat} | {r.idea_id or '-'} "
            f"| {r.verdict or '-'} | {r.acceptable} | {_cell(shown_dimension(r))} "
            f"| {'yes' if r.conflict else 'no'} | {_cell(failed)} | {r.judge_retries} "
            f"| {_cell(status)} | {r.cost_usd:.4f} |"
        )
    lines += ["", "## Per config", ""]
    for label in report.configs:
        mine = [r for r in report.rows if r.config == label]
        d1 = [r for r in mine if r.idea_id == "dev-01"]
        d1_done = sum(r.verdict == "already_done" for r in d1)
        d3 = [r.verdict or r.status for r in mine if r.idea_id == "dev-03"]
        conflicts = sum(bool(r.conflict) for r in mine)
        lines.append(
            f"- {label}: dev-01 already_done {d1_done}/{len(d1)}; "
            f"dev-03 verdicts: {', '.join(d3) or '-'}; "
            f"conflicts after retry {conflicts}/{len(mine)}; "
            f"cost ${sum(r.cost_usd for r in mine):.4f}"
        )
    if report.added:
        lines += ["", "## Added passages", ""]
        for a in report.added:
            counts = ", ".join(f"{k}: {v}" for k, v in a.passages_per_paper.items())
            lines.append(
                f"- {a.context}: added {len(a.added)} ({', '.join(a.added) or '-'}); already "
                f"present {len(a.already_present)} ({', '.join(a.already_present) or '-'}); "
                f"passages per paper after adding: {counts}"
            )
        added_all = {i for a in report.added for i in a.added}
        lines += ["", "## Quotes per run", ""]
        for r in report.rows:
            marks = ", ".join(f"{i} (added)" if i in added_all else i for i in r.quote_ids)
            lines.append(
                f"- {r.config} / {r.context} / repeat {r.repeat}: "
                f"{r.verdict or r.status}; quotes: {marks or '-'}"
            )
        lines += ["", "## Added passages cited per config", ""]
        for label in report.configs:
            mine = [r for r in report.rows if r.config == label]
            cites = ", ".join(
                f"{i}: {sum(i in r.added_cited for r in mine)}/{len(mine)} runs"
                for i in sorted(added_all)
            )
            lines.append(f"- {label}: {cites}")
    if report.skipped:
        lines += ["", "## Skipped contexts", ""]
        lines += [f"- {s.path}: {s.reason}" for s in report.skipped]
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
    parser.add_argument(
        "--context",
        action="append",
        type=Path,
        required=True,
        metavar="PATH",
        help="run checkpoint *.checkpoints.sqlite (repeatable; opened read-only)",
    )
    parser.add_argument(
        "--config",
        action="append",
        required=True,
        metavar="JUDGE_MD:MODEL_ID",
        help="judge prompt file and judge model (repeatable)",
    )
    parser.add_argument("--max-total", type=float, required=True, help="USD over all calls")
    parser.add_argument("--out", type=Path, default=None, help="Markdown report (+ .json)")
    parser.add_argument(
        "--repeats", type=int, default=1, help="runs per (config, context); default 1"
    )
    parser.add_argument(
        "--add-passages",
        type=Path,
        default=None,
        metavar="FILE",
        help="YAML list of {idea, paper, chunks}: processed chunks appended to the judge "
        "context of that idea (in memory only)",
    )
    parser.add_argument("--processed-dir", type=Path, default=PROCESSED_DIR)
    parser.add_argument("--dry-run", action="store_true", help="plan and worst case only")
    parser.add_argument("--benchmark", type=Path, default=BENCHMARK)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.max_total <= 0:
            raise ReplaySetupError("--max-total must be positive")
        if args.repeats < 1:
            raise ReplaySetupError("--repeats must be at least 1")
        settings = get_settings()
        configure_logging(settings.logging.level)
        if args.dry_run:  # no call is made: a placeholder key lets the clients be built
            settings = settings.model_copy(update={"openrouter_api_key": SecretStr("dry-run")})
        items = load_benchmark(args.benchmark)
        added = (
            load_add_passages(args.add_passages, items, args.processed_dir)
            if args.add_passages
            else {}
        )
        configs = [parse_config(c, settings) for c in args.config]
        loaded = [load_context(p, items) for p in args.context]
        loaded = [add_passages(c, added) if isinstance(c, LoadedContext) else c for c in loaded]
        contexts = [c for c in loaded if isinstance(c, LoadedContext)]
        skipped = [c for c in loaded if isinstance(c, SkippedContext)]
        if not contexts:
            raise ReplaySetupError("no usable context: " + "; ".join(s.reason for s in skipped))
        if args.dry_run:
            print(
                "\n".join(
                    dry_run_lines(
                        contexts,
                        skipped,
                        configs,
                        settings,
                        max_total=args.max_total,
                        repeats=args.repeats,
                    )
                )
            )
            return 0
        report = run_replay(
            contexts, skipped, configs, settings, max_total=args.max_total, repeats=args.repeats
        )
    except (ReplaySetupError, ConfigError, LLMConfigError, ValidationError, ValueError) as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        return 2
    if args.out:
        write_report(report, args.out)
    else:
        sys.stdout.write(render_markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
