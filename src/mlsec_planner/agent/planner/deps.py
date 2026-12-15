"""Injected dependencies of the planner graph: one dataclass per node, bundled in GraphDeps.

Nodes receive everything they talk to (LLMs, source clients, settings, the event sink)
through these objects. No module-level clients.

LLMs are only ever held as LLMClientDeps / ToolLLMClientDeps, never as a raw chat model:
every attempt then goes through llm_client.guarded_call / guarded_messages_call and the
budget guard (tests/planner/test_budget_guard_nodes.py enforces this).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from langgraph.checkpoint.base import BaseCheckpointSaver

from mlsec_planner.agent.planner.llm_client import LLMClientDeps, ToolLLMClientDeps
from mlsec_planner.agent.planner.passage_scorer import PassageScorer
from mlsec_planner.agent.planner.prompt_files import PromptFiles
from mlsec_planner.config import Settings
from mlsec_planner.events import EventSink
from mlsec_planner.experiments.estimate import EstimateCoefficients
from mlsec_planner.retrieval.strategies import RetrievalDeps
from mlsec_planner.tools.sources.base import SourceClient


@dataclass
class PlannerDeps:
    settings: Settings
    llm: LLMClientDeps  # returns PlanOut
    sink: EventSink
    prompts: PromptFiles = field(default_factory=PromptFiles)  # tests inject fixtures


@dataclass
class Gate1Deps:
    sink: EventSink


@dataclass
class LiteratureWorkerDeps:
    settings: Settings
    llm: ToolLLMClientDeps  # chooses search calls; arguments validated as SearchRequest
    sources: Sequence[SourceClient]  # Stream B clients; one search tool each (worker_tools)
    sink: EventSink
    prompts: PromptFiles = field(default_factory=PromptFiles)  # tests inject fixtures


@dataclass
class MergeDeps:
    settings: Settings  # saturation threshold
    sink: EventSink


@dataclass
class JudgeContextDeps:
    settings: Settings  # per-paper caps and context budget
    sink: EventSink
    scorer: PassageScorer | None = None  # None = choose passages by Passage.score (old way)


@dataclass
class JudgeDeps:
    settings: Settings
    llm: LLMClientDeps  # returns NoveltyOut
    sink: EventSink
    prompts: PromptFiles = field(default_factory=PromptFiles)  # tests inject fixtures


@dataclass
class DesignerDeps:
    settings: Settings
    llm: LLMClientDeps  # returns DesignOut, then the template's config
    sink: EventSink
    prompts: PromptFiles = field(default_factory=PromptFiles)  # tests inject fixtures
    # Chris has not measured these yet: None means the design carries no estimate.
    estimate_coefficients: EstimateCoefficients | None = None


@dataclass
class CriticDeps:
    settings: Settings
    llm: LLMClientDeps  # overclaiming check (O3) only; a different model family than the workers
    sink: EventSink
    prompts: PromptFiles = field(default_factory=PromptFiles)  # tests inject fixtures


@dataclass
class Gate2Deps:
    sink: EventSink


@dataclass
class WriterDeps:
    """No LLM: the writer renders the report from a fixed template."""

    settings: Settings
    sink: EventSink


@dataclass
class BudgetGuardDeps:
    """The guard never calls an LLM: it reads price, output cap, token estimator and tool
    schemas of the clients the next phase will use (the same objects as in
    LiteratureWorkerDeps / JudgeDeps), and builds the prompts from the same PromptFiles."""

    settings: Settings  # planner.worker_max_tool_calls
    sink: EventSink
    worker_llm: ToolLLMClientDeps
    judge_llm: LLMClientDeps
    prompts: PromptFiles = field(default_factory=PromptFiles)  # tests inject fixtures
    designer_llm: LLMClientDeps | None = None  # phase "design"; None: no estimate, the phase fits


@dataclass
class TargetedSearchDeps:
    """Local-KB index for the targeted in-paper search (no LLM). retrieval=None: the search
    finds nothing and the graph goes on with the first assessment."""

    settings: Settings
    sink: EventSink
    retrieval: RetrievalDeps | None


@dataclass
class GraphDeps:
    """Everything `build_graph` wires into the nodes."""

    planner: PlannerDeps
    gate1: Gate1Deps
    literature_worker: LiteratureWorkerDeps
    merge: MergeDeps
    judge_context: JudgeContextDeps
    judge: JudgeDeps
    designer: DesignerDeps
    critic: CriticDeps
    gate2: Gate2Deps
    writer: WriterDeps
    budget_guard: BudgetGuardDeps
    checkpointer: BaseCheckpointSaver[str] | None  # from checkpoint.make_checkpointer
    # None: no targeted search, whatever planner.targeted_search_enabled says
    targeted_search: TargetedSearchDeps | None = None
