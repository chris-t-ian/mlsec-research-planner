"""Frozen contracts for the MLsec Research Planner.

DRAFT for Chris's review. Decisions 1 to 5 of 2026-12-08 applied (see handoff doc, section 3).
v0.3.0: ruff-clean (line length 100), CHECKPOINT_TYPES allow-list for the LangGraph serializer.
v1.0.0: hyphen-insensitive quote matching, generator_epochs up to Synthcity defaults. FROZEN.
v1.0.1: Gate1Request.error (rejected resume value); ResearchPlan comment fixed (one entry per
        Gate 1 round, not per pivot).
v1.0.2: quote matching ignores `$` math delimiters; Gate2Request.error (rejected resume value);
        Gate1Request.error docstring names "refine after a verdict with pivots_left == 0".
v1.0.3: CriticReport.overclaim_status (O3 ran / failed / skipped / disabled)
v1.0.4: quote max_length = 1000 (before 500)
v1.0.5: NoveltyOut.uncovered_dimension + NoveltyOut.dimension_conflict(); quote sanity bound
        1000 -> 2000 (a judge quote over 1000 chars still killed a whole answer);
        CONTRACTS_VERSION constant fixed (it had stayed at 1.0.2 since v1.0.3).
v1.0.6: MIAGenLRAConfig.RUNNABLE = False (MIA core not implemented for the submission; the
        config is a validated experiment plan); ADULT_N_RECORDS constant.
v1.0.7: PlanOut.target_terms (concrete datasets/models/systems named in the idea; default [],
        so older checkpoints load; the planner node keeps only terms found in the idea).
Do not add `from __future__ import annotations`: the checkpoint coverage test resolves
PlannerState with get_type_hints().

Rules
-----
- Types, enums, constants and validators only. No I/O, no LLM calls, no imports
  from the legacy Q&A path, no LangChain/LangGraph imports.
  One deliberate exception: `normalize_for_quote_match` / `quote_matches`, because the
  judge node and the critic must share one definition of "verbatim".
- Owned by Chris. Streams never edit this file. Bump CONTRACTS_VERSION on every change
  (the demo-mode cache and stored reports are keyed by it).
- Two kinds of models:
  * `...Out` models are LLM output schemas: small, flat, `extra="forbid"`. The LLM fills them.
    Numeric bounds live in Pydantic validators, not only in the JSON schema, because
    providers differ in which JSON-schema keywords they enforce.
    Strict mode (e.g. DeepSeek) requires every property to be required: fields with a
    default that code sets (`FIXED_FIELDS`) are removed from the schema sent to the LLM.
    Client sends `provider.require_parameters: true` on OpenRouter so requests only hit
    endpoints that support `response_format`. Never send a union as an LLM schema.
  * Records are built by code from `...Out` models plus deterministic data (ids, costs,
    estimates). Never ask the LLM for a record.
- Cross-object checks (does this paper_id exist in the judged set?) use Pydantic
  validation context: `NoveltyOut.model_validate(data, context=ctx.as_dict())`.
"""

import operator
import re
import unicodedata
from enum import StrEnum
from typing import Annotated, Any, ClassVar, Literal, TypedDict

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)

CONTRACTS_VERSION = "1.0.7"

# ---------------------------------------------------------------------------
# Constants that define correctness (tunables such as top_k live in settings.yaml)
# ---------------------------------------------------------------------------
MAX_WORKERS = 3
MAX_PIVOTS = 2
MAX_REVISIONS = 2
MAX_JUDGE_RETRIES = 1  # decision 3: one retry on quote mismatch, then drop failing quotes
MIN_SEEDS = 3
MIN_EVENTS_AT_FPR = 10  # n_nonmembers * fpr must reach this for a TPR@FPR metric
ADULT_N_RECORDS = 48_842  # Adult (UCI), train + test; Ward et al. 2025 setup

# ---------------------------------------------------------------------------
# Shared primitives
# ---------------------------------------------------------------------------


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


# Normalised ids. Dedupe matches a paper on any of its ids (paper_id + alt_ids).
# arXiv ids carry no version suffix. `local:` covers corpus papers without an
# arXiv id or DOI (e.g. Xue 2026).
PAPER_ID_RE = (
    r"^(arxiv:\d{4}\.\d{4,5}"
    r"|arxiv:[a-z\-]+(\.[A-Z]{2})?/\d{7}"
    r"|doi:10\.\d{4,9}/\S+"
    r"|s2:[0-9a-f]{40}"
    r"|openalex:W\d+"
    r"|local:[a-z0-9_\-]+)$"
)
PaperId = Annotated[str, StringConstraints(pattern=PAPER_ID_RE)]
# Format: "<paper_id>#<chunk_idx>" or "<paper_id>#abstract"
PassageId = Annotated[str, StringConstraints(min_length=3, max_length=200)]

# Decision 5: the planner assigns one primary topic. Always used for template selection
# (TOPIC_TO_TEMPLATE). Used as a local-KB retrieval filter only if the Day 3 test shows it
# helps, and then always with fallback to unfiltered search when results < k.
Topic = Literal[
    # v1
    "membership_inference",
    "differential_privacy",
    "model_inversion",
    "data_extraction",
    "prompt_injection",
    "other",
    # v2
    "interpretability_robustness",
    "latent_monitors",
    "refusal_and_jailbreaks",
    "steering",
    "backdoors_hidden_objectives",
    "unlearning",
    "mechinterp_foundations",
]


class Source(StrEnum):
    LOCAL_KB = "local_kb"
    ARXIV = "arxiv"
    SEMANTIC_SCHOLAR = "semantic_scholar"
    OPENALEX = "openalex"


class RunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    STOPPED_BY_USER = "stopped_by_user"
    BUDGET_EXHAUSTED = "budget_exhausted"
    FAILED = "failed"


class ValidationCtx(StrictModel):
    """What the judge is allowed to reference: exactly the papers/passages in its context."""

    known_paper_ids: frozenset[str]
    passage_to_paper: dict[str, str]  # passage_id -> paper_id

    def as_dict(self) -> dict[str, Any]:
        return {"known_paper_ids": self.known_paper_ids, "passage_to_paper": self.passage_to_paper}


# ---------------------------------------------------------------------------
# Quote matching (decision 3). Exact substring after normalisation. No fuzzy matching.
# ---------------------------------------------------------------------------

_LINEBREAK_HYPHEN = re.compile(r"-\s*\n\s*")
_WS = re.compile(r"\s+")


def normalize_for_quote_match(text: str) -> str:
    """Make quote matching insensitive to typography, not to wording.

    NFKC (also resolves ligatures such as 'fi'), drop soft hyphens, unify quotes and
    dashes, join words split at a line break, then drop ALL hyphens. Dropping every hyphen
    (on both sides) makes "data-driven" match a passage with "data-\ndriven" (which joins
    to "datadriven"); the cost is that "non-member" also matches "nonmember", which is fine
    for a verbatim check. Then drop every `$` (v1.0.2): LaTeX sources keep `$...$` math
    delimiters and quoting LLMs often drop them; the cost is that "$5" matches "5". Then
    collapse whitespace and casefold.
    """
    t = unicodedata.normalize("NFKC", text)
    t = t.translate(
        str.maketrans(
            {
                "\u2018": "'",  # left single quote
                "\u2019": "'",  # right single quote
                "\u201c": '"',  # left double quote
                "\u201d": '"',  # right double quote
                "\u2010": "-",  # hyphen
                "\u2011": "-",  # non-breaking hyphen
                "\u2013": "-",  # en dash
                "\u2014": "-",  # em dash
                "\u2212": "-",  # minus sign
                "\u00ad": None,  # soft hyphen
            }
        )
    )
    t = _LINEBREAK_HYPHEN.sub("", t)
    t = t.replace("-", "")
    t = t.replace("$", "")
    return _WS.sub(" ", t).strip().casefold()


def quote_matches(quote: str, passage_text: str) -> bool:
    return normalize_for_quote_match(quote) in normalize_for_quote_match(passage_text)


# ---------------------------------------------------------------------------
# Errors as values (never raised across a node boundary)
# ---------------------------------------------------------------------------


class ToolError(StrictModel):
    source: Source
    kind: Literal["rate_limited", "timeout", "http", "parse", "not_found", "budget"]
    retryable: bool
    message: str = Field(max_length=500)
    query: str | None = None


# ---------------------------------------------------------------------------
# Planner
# ---------------------------------------------------------------------------


class SubQuestion(StrictModel):
    id: Annotated[str, StringConstraints(pattern=r"^q[1-3]$")]
    question: str = Field(min_length=10, max_length=400)
    search_queries: list[Annotated[str, StringConstraints(min_length=3, max_length=200)]] = Field(
        min_length=1, max_length=4
    )
    rationale: str = Field(max_length=400)


class PlanOut(StrictModel):
    """LLM output of the Planner."""

    restated_idea: str = Field(min_length=20, max_length=800)
    sub_questions: list[SubQuestion] = Field(min_length=1, max_length=MAX_WORKERS)
    key_terms: list[str] = Field(max_length=12)
    # Concrete datasets, models or systems named in the idea (targeted in-paper search).
    # The planner node drops every term that does not occur in the idea text.
    target_terms: list[Annotated[str, StringConstraints(min_length=2, max_length=60)]] = Field(
        default_factory=list, max_length=4
    )
    topic: Topic | None  # primary topic; None = unsure (no template, no filter). Editable at Gate 1
    assumptions: list[str] = Field(max_length=5)

    @field_validator("sub_questions")
    @classmethod
    def _unique_ids(cls, v: list[SubQuestion]) -> list[SubQuestion]:
        ids = [q.id for q in v]
        if len(ids) != len(set(ids)):
            raise ValueError("sub_question ids must be unique")
        return v


class ResearchPlan(StrictModel):
    """Record: one plan per Gate 1 round.

    `plans` holds one entry per Gate 1 round. The pivot counter increments only after an
    ALREADY_DONE verdict, so several plans may share a pivot number; the last one wins.
    """

    idea: str  # idea text this plan was made from (original or refined)
    pivot: int = Field(ge=0, le=MAX_PIVOTS)
    plan: PlanOut
    avoid_paper_ids: list[PaperId] = []  # closest_work of the previous pivot


# ---------------------------------------------------------------------------
# Literature (tool I/O + worker I/O)
# ---------------------------------------------------------------------------


class SearchRequest(StrictModel):
    """Argument schema of every search tool. This is what the LLM sees for function calling."""

    query: str = Field(min_length=3, max_length=300)
    max_results: int = Field(default=10, ge=1, le=25)
    year_from: int | None = Field(default=None, ge=1990, le=2100)
    topic: Topic | None = None  # only honoured by local_kb, and only if the filter is enabled


class PaperRef(StrictModel):
    paper_id: PaperId
    alt_ids: list[PaperId] = []
    title: str
    authors: list[str] = []
    year: int | None = Field(default=None, ge=1990, le=2100)
    venue: str | None = None
    url: str | None = None
    found_via: list[Source] = Field(min_length=1)
    in_local_kb: bool = False


class Passage(StrictModel):
    """Retrieved text the judge may quote from. Quotes are checked against `text`."""

    passage_id: PassageId
    paper_id: PaperId
    kind: Literal["chunk", "abstract"]
    text: str = Field(min_length=1, max_length=4000)
    section: str | None = None
    source: Source
    score: float | None = None


class SearchResponse(StrictModel):
    """Return value of every source client.

    The LLM gets a rendered, spotlighted view of it, not this object.
    """

    source: Source
    request: SearchRequest
    papers: list[PaperRef] = []
    passages: list[Passage] = []
    from_cache: bool = False
    error: ToolError | None = None


class WorkerTask(StrictModel):
    """Payload of `Send("literature_worker", ...)`."""

    run_id: str
    pivot: int = Field(ge=0, le=MAX_PIVOTS)
    round: int = Field(ge=0)
    sub_question: SubQuestion
    exclude_paper_ids: list[PaperId] = []
    max_tool_calls: int = Field(ge=1, le=12)
    budget_usd_remaining: float = Field(ge=0)


class LiteratureFindings(StrictModel):
    """Output of one worker for one round. Tagged with pivot/round instead of reset by a reducer."""

    pivot: int
    round: int
    sub_question_id: str
    papers: list[PaperRef]
    passages: list[Passage]
    queries_run: list[tuple[Source, str]]
    sources_ok: list[Source]
    errors: list[ToolError] = []


class MergedLiterature(StrictModel):
    """Output of the merge/dedupe step for the current pivot. Everything retrieved,
    before any cut for the judge's context."""

    pivot: int
    rounds: int
    papers: list[PaperRef]  # deduped on paper_id + alt_ids
    passages: list[Passage]
    sources_ok: list[Source]
    sources_failed: list[Source]
    new_papers_last_round: int
    saturated: bool  # threshold lives in settings.yaml


class JudgeContext(StrictModel):
    """What actually goes into the judge prompt after dedupe, per-paper caps and the
    context budget. Decision 1: only these papers count as 'judged'."""

    papers: list[PaperRef]
    passages: list[Passage]

    @model_validator(mode="after")
    def _passages_belong_to_papers(self) -> "JudgeContext":
        ids = {p.paper_id for p in self.papers}
        orphans = {p.passage_id for p in self.passages if p.paper_id not in ids}
        if orphans:
            raise ValueError(f"passages without a paper in context: {sorted(orphans)[:5]}")
        return self

    def validation_ctx(self) -> ValidationCtx:
        return ValidationCtx(
            known_paper_ids=frozenset(p.paper_id for p in self.papers),
            passage_to_paper={p.passage_id: p.paper_id for p in self.passages},
        )


# ---------------------------------------------------------------------------
# Novelty judge
# ---------------------------------------------------------------------------


class Verdict(StrEnum):
    ALREADY_DONE = "already_done"
    PARTIALLY_DONE = "partially_done"
    NO_PRIOR_WORK_FOUND = "no_prior_work_found"  # never "novel"


Confidence = Literal["low", "medium", "high"]  # categorical on purpose; LLM floats are uncalibrated


class QuoteOut(StrictModel):
    passage_id: PassageId
    quote: str = Field(min_length=1, max_length=2000)  # verbatim; checked with quote_matches()


class ClosestWorkOut(StrictModel):
    paper_id: PaperId
    overlap: str = Field(max_length=600)
    difference: str = Field(max_length=600)
    quotes: list[QuoteOut] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def _refs_exist(self, info: ValidationInfo) -> "ClosestWorkOut":
        ctx = info.context
        if not ctx:
            return self
        if self.paper_id not in ctx["known_paper_ids"]:
            raise ValueError(f"paper_id {self.paper_id} was not in the judge context")
        for q in self.quotes:
            owner = ctx["passage_to_paper"].get(q.passage_id)
            if owner is None:
                raise ValueError(f"passage_id {q.passage_id} was not in the judge context")
            if owner != self.paper_id:
                raise ValueError(f"passage {q.passage_id} belongs to {owner}, not {self.paper_id}")
        return self


# Judge v1.3: the dimension of the core claim that the closest paper does not cover.
# "none" means the closest paper covers all four, which makes the verdict already_done.
UncoveredDimension = Literal["method_family", "threat_model", "target", "measured_quantity", "none"]


class NoveltyOut(StrictModel):
    """LLM output of the Novelty judge.

    `uncovered_dimension` vs `verdict` is NOT validated here: a contradiction must not make
    the whole answer invalid. The judge node calls `dimension_conflict()` and sends a non-None
    result to the judge retry as a problem line; if it survives the retry, it is recorded.
    """

    verdict: Verdict
    confidence: Confidence
    uncovered_dimension: UncoveredDimension = Field(
        description=(
            "Dimension of the core claim that the closest paper does not cover; "
            "'none' if it covers all four"
        )
    )
    closest_work: list[ClosestWorkOut] = Field(max_length=5)
    reasoning: str = Field(max_length=1500)
    open_gaps: list[str] = Field(max_length=5)  # input for a pivot

    @model_validator(mode="after")
    def _evidence_required(self) -> "NoveltyOut":
        if self.verdict != Verdict.NO_PRIOR_WORK_FOUND and not self.closest_work:
            raise ValueError(f"verdict {self.verdict} needs at least one closest_work with a quote")
        return self

    def dimension_conflict(self) -> str | None:
        """Problem line if verdict and uncovered_dimension contradict judge rule v1.3, else None.

        partially_done needs an uncovered dimension; already_done needs "none".
        no_prior_work_found accepts any value (there may be no closest paper at all).
        """
        if self.verdict == Verdict.PARTIALLY_DONE and self.uncovered_dimension == "none":
            return (
                "uncovered_dimension is 'none' but the verdict is partially_done: either name "
                "the dimension the closest paper does not cover, or the verdict is already_done"
            )
        if self.verdict == Verdict.ALREADY_DONE and self.uncovered_dimension != "none":
            return (
                f"uncovered_dimension is '{self.uncovered_dimension}' but the verdict is "
                "already_done: either the verdict is partially_done, or the dimension is 'none'"
            )
        return None


class NoveltyAssessment(StrictModel):
    """Record, built by the judge node after quote verification (decision 3).

    Judge node flow: validate NoveltyOut with JudgeContext.validation_ctx() -> check every
    quote with quote_matches() -> on mismatch retry once (MAX_JUDGE_RETRIES) naming the
    failing quotes -> still failing: record them in `failed_quotes`. The critic re-runs the
    same check as a second line of defence (target="assessment", blocker shown at Gate 2).
    """

    pivot: int
    judgement: NoveltyOut  # as returned by the LLM (last attempt)
    confidence: Confidence  # effective confidence after deterministic caps (decision 1)
    judge_retries: int = Field(ge=0, le=MAX_JUDGE_RETRIES)
    failed_quotes: list[QuoteOut] = []
    judged_paper_ids: list[PaperId]  # papers in JudgeContext
    n_papers_retrieved: int = Field(ge=0)  # MergedLiterature, before the cut; secondary info
    sources_ok: list[Source]
    sources_failed: list[Source]

    @model_validator(mode="after")
    def _invariants(self) -> "NoveltyAssessment":
        if len(set(self.judged_paper_ids)) != len(self.judged_paper_ids):
            raise ValueError("judged_paper_ids must be unique")
        if self.n_papers_retrieved < len(self.judged_paper_ids):
            raise ValueError("cannot judge more papers than were retrieved")
        # Decision 1: a 'not found' with a failed source can never be high confidence.
        if (
            self.judgement.verdict == Verdict.NO_PRIOR_WORK_FOUND
            and self.sources_failed
            and self.confidence == "high"
        ):
            raise ValueError(
                "no_prior_work_found with failed sources: confidence must be capped at medium"
            )
        order = {"low": 0, "medium": 1, "high": 2}
        if order[self.confidence] > order[self.judgement.confidence]:
            raise ValueError("effective confidence can only be lowered, never raised")
        return self

    @property
    def n_papers_judged(self) -> int:
        return len(self.judged_paper_ids)

    @property
    def verified(self) -> bool:
        """False if a verdict that needs evidence has no quote left after verification."""
        if self.judgement.verdict == Verdict.NO_PRIOR_WORK_FOUND:
            return True
        failed = {(q.passage_id, q.quote) for q in self.failed_quotes}
        return any(
            (q.passage_id, q.quote) not in failed
            for cw in self.judgement.closest_work
            for q in cw.quotes
        )

    @property
    def label(self) -> str:
        sources = ", ".join(self.sources_ok) or "none"
        tail = f" (sources: {sources}"
        if self.sources_failed:
            tail += f"; unavailable: {', '.join(self.sources_failed)}"
        tail += ")"
        if self.judgement.verdict == Verdict.NO_PRIOR_WORK_FOUND:
            n = self.n_papers_judged
            return (
                f"No prior work found among {n} paper{'s' if n != 1 else ''} judged, "
                f"from {self.n_papers_retrieved} retrieved{tail}"
            )
        base = self.judgement.verdict.replace("_", " ").capitalize()
        return base + ("" if self.verified else " [UNVERIFIED: no quote matched its source]") + tail


# ---------------------------------------------------------------------------
# Human-in-the-loop gates (interrupt payloads and resume values)
# ---------------------------------------------------------------------------


class Gate1Request(StrictModel):
    """Shown after the Planner, and again after an ALREADY_DONE verdict.

    `error` is set when the previous resume value was rejected: a refine with
    pivots_left == 0, or a resume value that fails Gate1Decision validation. There is no
    allowed_actions field: pivots_left == 0 already implies that refine is unavailable.
    """

    kind: Literal["gate1"] = "gate1"
    plan: ResearchPlan
    assessment: NoveltyAssessment | None  # None on the first pass
    pivots_left: int = Field(ge=0, le=MAX_PIVOTS)
    error: str | None = Field(default=None, max_length=500)


class Gate1Decision(StrictModel):
    # continue: first pass = search with this plan; after ALREADY_DONE = design anyway (replication)
    # refine: pivot (counts against MAX_PIVOTS), give a refined idea or an edited plan
    action: Literal["continue", "refine", "stop"]
    refined_idea: str | None = None
    edited_plan: PlanOut | None = None  # also the way to correct the topic
    note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _refine_needs_content(self) -> "Gate1Decision":
        if self.action == "refine" and not (self.refined_idea or self.edited_plan):
            raise ValueError("refine needs refined_idea or edited_plan")
        return self


class Gate2Decision(StrictModel):
    action: Literal["approve", "revise", "stop"]
    feedback: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _revise_needs_feedback(self) -> "Gate2Decision":
        if self.action == "revise" and not self.feedback:
            raise ValueError("revise needs feedback")
        return self


# ---------------------------------------------------------------------------
# Experiment configs (validated YAML for the hand-written runner)
# ---------------------------------------------------------------------------

ExperimentId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_\-]{2,63}$")]


class ExperimentConfigBase(StrictModel):
    RUNNABLE: ClassVar[bool] = False  # runner refuses configs whose template is not runnable
    # Set by code, removed from the LLM schema.
    FIXED_FIELDS: ClassVar[frozenset[str]] = frozenset({"template"})

    experiment_id: ExperimentId
    hypothesis: str = Field(min_length=20, max_length=600)
    # Example configs use 5 seeds (Ward et al. 2025).
    seeds: list[int] = Field(min_length=MIN_SEEDS, max_length=20)

    @field_validator("seeds")
    @classmethod
    def _unique_seeds(cls, v: list[int]) -> list[int]:
        if len(set(v)) != len(v):
            raise ValueError("seeds must be unique")
        if any(s < 0 for s in v):
            raise ValueError("seeds must be non-negative")
        return v

    @classmethod
    def llm_json_schema(cls) -> dict[str, Any]:
        """JSON schema for the designer: FIXED_FIELDS removed, every remaining field required
        (strict mode). Defaults are dropped from the schema; Pydantic still applies bounds."""
        schema = cls.model_json_schema()
        props = {k: v for k, v in schema["properties"].items() if k not in cls.FIXED_FIELDS}
        for v in props.values():
            v.pop("default", None)
        schema["properties"] = props
        schema["required"] = list(props)
        schema["additionalProperties"] = False
        return schema


# Metric choice follows Ward et al. 2025 (arXiv:2508.21146), who report AUC and TPR at
# FPR = 0, 0.01 and 0.1. TPR@FPR=0 hinges on the single highest-scoring nonmember, so it
# is a secondary metric only and must never carry a claim (critic: overclaiming).
MIAMetric = Literal["auc", "tpr_at_fpr_1e-1", "tpr_at_fpr_1e-2"]
MIASecondaryMetric = Literal["tpr_at_fpr_0", "balanced_accuracy"]
_FPR_OF_METRIC = {"tpr_at_fpr_1e-1": 1e-1, "tpr_at_fpr_1e-2": 1e-2}


class MIAGenLRAConfig(ExperimentConfigBase):
    """No-box MIA on synthetic tabular data (Gen-LRA). Schema only: a validated experiment
    plan. The attack is not implemented (experiments/mia_gen_lra.py is a stub), so the
    template is not runnable; loader, runner and critic T1 treat it like the other stubs.

    Setup and bounds follow Ward et al. 2025 (arXiv:2508.21146):
    - Main benchmark: 80/10/10 split into train T / holdout H / reference R, |S| = |T|,
      evaluation on min(1000, |H|) members from T plus as many nonmembers from H, 5 seeds,
      Gen-LRA with k = 10, generators with Synthcity defaults. Adult = 48,842 records
      -> paper-faithful T is about 39k, hence n_members <= 40,000.
    - Their ablations train generators on min(0.8|D|, N) records with N = 1000 or 250,
      which justifies the CPU regime (n_members around 1000) and the lower bound of 250.
    - The paper reports no per-dataset TVAE result for Adult: the sanity case reproduces
      the direction of the finding, not a published number.
    Upper bounds are not a CPU guard; compute_estimate warns instead.
    - generator_epochs = Synthcity n_iter: defaults are 1000 (TVAE) and 2000 (CTGAN), with
      early stopping; SDV uses 300 epochs. Upper bound 2000 so the paper setup is expressible.
    Future work (runner): time TVAE and CTGAN fits before setting RUNNABLE = True;
    Synthcity vs SDV: document the defaults if SDV is used.
    """

    RUNNABLE: ClassVar[bool] = False
    FIXED_FIELDS: ClassVar[frozenset[str]] = frozenset({"template", "dataset", "attack"})

    template: Literal["mia_gen_lra"] = "mia_gen_lra"
    dataset: Literal["adult"] = "adult"
    attack: Literal["gen_lra"] = "gen_lra"
    generator: Literal["tvae", "ctgan"]
    generator_epochs: int = Field(ge=10, le=2000)
    n_members: int = Field(ge=250, le=40_000)  # |T|, generator training set
    n_synthetic: int = Field(ge=250, le=40_000)  # paper: |S| = |T|
    n_reference: int = Field(ge=250, le=10_000)  # |R|, attacker's population data
    n_target_members: int = Field(ge=100, le=1_000)  # paper: min(1000, |H|)
    n_target_nonmembers: int = Field(ge=100, le=1_000)  # balanced with members in the paper
    k: int = Field(default=10, ge=1, le=50)  # Gen-LRA neighbourhood size; paper default 10
    baselines: list[Literal["dcr", "dcr_diff", "domias"]] = Field(min_length=1)
    metrics: list[MIAMetric] = Field(min_length=1)
    secondary_metrics: list[MIASecondaryMetric] = []

    @model_validator(mode="after")
    def _sample_sizes(self) -> "MIAGenLRAConfig":
        if self.n_target_members > self.n_members:
            raise ValueError("n_target_members cannot exceed n_members")
        for m in self.metrics:
            fpr = _FPR_OF_METRIC.get(m)
            if fpr is not None and self.n_target_nonmembers * fpr < MIN_EVENTS_AT_FPR:
                need = int(MIN_EVENTS_AT_FPR / fpr)
                raise ValueError(f"{m} needs n_target_nonmembers >= {need}")
        return self


class SAEFeatureSuppressionConfig(ExperimentConfigBase):
    """Stub: schema only, GPU. Not runnable."""

    FIXED_FIELDS: ClassVar[frozenset[str]] = frozenset({"template", "model"})

    template: Literal["sae_feature_suppression"] = "sae_feature_suppression"
    model: Literal["gpt2-small"] = "gpt2-small"
    sae_release: str
    layer: int = Field(ge=0, le=11)
    feature_ids: list[int] = Field(min_length=1, max_length=10)
    suffix_tokens: int = Field(ge=1, le=64)
    fluency_constraint: Literal["perplexity", "none"]
    n_prompts: int = Field(ge=50, le=5_000)
    baselines: list[Literal["random_suffix", "no_suffix"]] = Field(min_length=1)
    metrics: list[Literal["feature_activation_drop", "output_kl", "attack_success_rate"]] = Field(
        min_length=1
    )


class BackdoorPoisoningConfig(ExperimentConfigBase):
    """Stub: schema only. Not runnable."""

    template: Literal["backdoor_poisoning"] = "backdoor_poisoning"
    dataset: Literal["mnist", "cifar10"]
    poison_rate: float = Field(ge=0.001, le=0.2)
    trigger: Literal["patch", "blend"]
    baselines: list[Literal["clean_model"]] = Field(min_length=1)
    metrics: list[Literal["clean_accuracy", "attack_success_rate"]] = Field(min_length=1)


ExperimentConfig = Annotated[
    MIAGenLRAConfig | SAEFeatureSuppressionConfig | BackdoorPoisoningConfig,
    Field(discriminator="template"),
]

TemplateName = Literal["mia_gen_lra", "sae_feature_suppression", "backdoor_poisoning"]

TEMPLATES: dict[str, type[ExperimentConfigBase]] = {
    "mia_gen_lra": MIAGenLRAConfig,
    "sae_feature_suppression": SAEFeatureSuppressionConfig,
    "backdoor_poisoning": BackdoorPoisoningConfig,
}

# Decision 2: code picks the template from the plan's topic; the LLM never chooses it.
# Topics not listed (and topic None) have no template: the design is prose only.
TOPIC_TO_TEMPLATE: dict[str, TemplateName] = {
    "membership_inference": "mia_gen_lra",
    "backdoors_hidden_objectives": "backdoor_poisoning",
    "interpretability_robustness": "sae_feature_suppression",
    "latent_monitors": "sae_feature_suppression",
    "steering": "sae_feature_suppression",
}


def template_for(topic: Topic | None) -> TemplateName | None:
    return TOPIC_TO_TEMPLATE.get(topic) if topic else None


class DesignOut(StrictModel):
    """LLM output of the Experiment designer (prose part). The config is a second
    structured output with TEMPLATES[template].llm_json_schema(), only if a template exists."""

    rationale: str = Field(max_length=1500)
    expected_outcome: str = Field(max_length=600)
    falsified_if: str = Field(min_length=10, max_length=600)
    threats_to_validity: list[str] = Field(min_length=1, max_length=6)


class ComputeEstimate(StrictModel):
    """Filled by `compute_estimate()`, never by the LLM."""

    cpu_hours: float = Field(ge=0)
    gpu_hours: float = Field(ge=0)
    needs_gpu: bool
    est_usd: float = Field(ge=0)
    runnable_locally: bool
    basis: str  # how the number was derived
    warnings: list[str] = []


class ExperimentDesign(StrictModel):
    """Record."""

    revision: int = Field(ge=0, le=MAX_REVISIONS)
    topic: Topic | None  # copied from the plan the design was made for
    template: TemplateName | None  # = template_for(topic); None means prose-only design
    design: DesignOut
    config: ExperimentConfig | None = None
    estimate: ComputeEstimate | None = None

    @model_validator(mode="after")
    def _template_consistent(self) -> "ExperimentDesign":
        if self.template != template_for(self.topic):
            expected = template_for(self.topic)
            raise ValueError(f"template must be {expected!r} for topic {self.topic!r}")
        if (self.template is None) != (self.config is None):
            raise ValueError("config must be present iff a template exists")
        if self.config is not None and self.config.template != self.template:
            raise ValueError("config.template differs from template")
        if self.config is None and self.estimate is not None:
            raise ValueError("no estimate without a config")
        return self


# ---------------------------------------------------------------------------
# Critic
# ---------------------------------------------------------------------------


class CheckName(StrEnum):
    QUOTE_MATCH = "quote_match"
    BASELINE = "baseline"
    SEEDS = "seeds"
    SAMPLE_SIZE = "sample_size"
    BUDGET = "budget"
    TEMPLATE_RUNNABLE = "template_runnable"
    OVERCLAIMING = "overclaiming"  # the only LLM check


OverclaimStatus = Literal["ok", "failed", "skipped_budget", "disabled"]


class OverclaimItemOut(StrictModel):
    claim: str = Field(max_length=500)
    problem: str = Field(max_length=500)
    suggested_rewrite: str = Field(max_length=500)


class OverclaimOut(StrictModel):
    """LLM output of the overclaiming check (different model family than the workers)."""

    items: list[OverclaimItemOut] = Field(max_length=10)


class CriticFinding(StrictModel):
    check: CheckName
    origin: Literal["deterministic", "llm"]
    severity: Literal["blocker", "warning"]
    # "design": routes back to the designer (max MAX_REVISIONS).
    # "assessment": never routes; shown as a blocker at Gate 2 (decision 3).
    target: Literal["assessment", "design"]
    message: str = Field(max_length=800)
    ref: str | None = None  # passage_id, config field, ...


class CriticReport(StrictModel):
    """Result of one Critic pass.

    `overclaim_status` says whether the LLM overclaiming check (O3) ran:
    - "ok": it ran; its findings (origin "llm") are in `findings`, possibly none.
    - "failed": the LLM call or its output validation failed; no LLM findings.
    - "skipped_budget": skipped because the remaining budget could not cover it.
    - "disabled": not run by configuration (also the default for reports built without it).
    An evaluation of overclaim recall must count only reports with "ok": an empty finding list
    means "nothing found" only then.
    """

    revision: int
    findings: list[CriticFinding]
    overclaim_status: OverclaimStatus = "disabled"

    @model_validator(mode="after")
    def _llm_findings_need_ok(self) -> "CriticReport":
        if self.overclaim_status != "ok" and any(f.origin == "llm" for f in self.findings):
            raise ValueError("findings with origin 'llm' require overclaim_status 'ok'")
        return self

    @property
    def blocked(self) -> bool:
        return any(f.severity == "blocker" for f in self.findings)

    @property
    def needs_redesign(self) -> bool:
        return any(f.severity == "blocker" and f.target == "design" for f in self.findings)


class Gate2Request(StrictModel):
    """Shown after the Critic.

    `error` is set when the previous resume value was rejected: a revise with
    revisions_left == 0, or a resume value that fails Gate2Decision validation. Field names
    and messages only, never submitted values (same rule as Gate1Request.error).
    """

    kind: Literal["gate2"] = "gate2"
    assessment: NoveltyAssessment
    design: ExperimentDesign
    critic: CriticReport
    revisions_left: int = Field(ge=0, le=MAX_REVISIONS)
    error: str | None = Field(default=None, max_length=500)


# ---------------------------------------------------------------------------
# Cost and budget
# ---------------------------------------------------------------------------


class LLMCall(StrictModel):
    node: str
    model: str
    tokens_in: int = Field(ge=0)
    tokens_out: int = Field(ge=0)
    usd: float = Field(ge=0)
    latency_s: float = Field(ge=0)
    from_cache: bool = False


# ---------------------------------------------------------------------------
# Final report
# ---------------------------------------------------------------------------


class ResearchReport(StrictModel):
    contracts_version: str = CONTRACTS_VERSION
    run_id: str
    status: RunStatus
    idea: str
    plans: list[ResearchPlan]  # one per Gate 1 round (see ResearchPlan), last one wins
    assessment: NoveltyAssessment | None
    design: ExperimentDesign | None
    critic: CriticReport | None
    cost_usd: float = Field(ge=0)
    n_llm_calls: int = Field(ge=0)
    warnings: list[str] = []


# ---------------------------------------------------------------------------
# Checkpoint serializer allow-list
# ---------------------------------------------------------------------------

# Every type that LangGraph stores at the top level of a checkpoint: PlannerState values,
# Send payloads, interrupt payloads and resume values, plus enums. Nested models (PlanOut,
# SubQuestion, ...) are not needed. The graph builds its serializer with
# JsonPlusSerializer(allowed_msgpack_modules=checkpoint_allowlist()).
# Tests run with LANGGRAPH_STRICT_MSGPACK=true, so a missing type fails loudly.
# Add a type here whenever a new model enters PlannerState, Send, interrupt or resume.
CHECKPOINT_TYPES: tuple[type, ...] = (
    # state values
    ResearchPlan,
    Gate1Decision,
    LiteratureFindings,
    MergedLiterature,
    JudgeContext,
    NoveltyAssessment,
    ExperimentDesign,
    CriticReport,
    Gate2Decision,
    LLMCall,
    ToolError,
    ResearchReport,
    # Send payload
    WorkerTask,
    # interrupt payloads
    Gate1Request,
    Gate2Request,
    # enums
    RunStatus,
    Source,
    Verdict,
    CheckName,
)


def checkpoint_allowlist() -> list[tuple[str, str]]:
    return [(t.__module__, t.__qualname__) for t in CHECKPOINT_TYPES]


# ---------------------------------------------------------------------------
# Graph state
# ---------------------------------------------------------------------------


class PlannerState(TypedDict, total=False):
    """LangGraph state. Values are the models above; nodes return partial dicts.

    Accumulating keys use operator.add. Findings are never reset: they are tagged with
    pivot/round and the merge step filters on the current pivot. This keeps the history
    for the report and avoids a custom reset reducer.
    """

    # input
    run_id: str
    idea: str
    demo_mode: bool
    budget_usd: float
    # planning
    plans: Annotated[list[ResearchPlan], operator.add]
    pivots: int
    gate1: Gate1Decision | None
    # literature
    lit_round: int
    findings: Annotated[list[LiteratureFindings], operator.add]
    literature: MergedLiterature | None
    judge_context: JudgeContext | None
    # judgement and design
    assessment: NoveltyAssessment | None
    design: ExperimentDesign | None
    critic: CriticReport | None
    revisions: int
    gate2: Gate2Decision | None
    # bookkeeping
    llm_calls: Annotated[list[LLMCall], operator.add]
    errors: Annotated[list[ToolError], operator.add]
    status: RunStatus
    report: ResearchReport | None


def spent_usd(state: PlannerState) -> float:
    return sum(c.usd for c in state.get("llm_calls", []))


def current_plan(state: PlannerState) -> ResearchPlan | None:
    plans = state.get("plans", [])
    return plans[-1] if plans else None
