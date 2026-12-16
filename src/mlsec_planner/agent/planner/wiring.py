"""Production wiring of GraphDeps: one source infra and one set of clients per run.

`build_infra` and `build_source_clients` are called exactly once here; every literature
worker (concurrent Send branches) gets the same client instances through the one
LiteratureWorkerDeps. Per-worker construction would defeat the LocalKB lock and the shared
rate limiters. The caller owns the returned infra and must close it (`Wiring.close`).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from mlsec_planner.agent.planner.checkpoint import make_checkpointer
from mlsec_planner.agent.planner.deps import (
    BudgetGuardDeps,
    CriticDeps,
    DesignerDeps,
    Gate1Deps,
    Gate2Deps,
    GraphDeps,
    JudgeContextDeps,
    JudgeDeps,
    LiteratureWorkerDeps,
    MergeDeps,
    PlannerDeps,
    TargetedSearchDeps,
    WriterDeps,
)
from mlsec_planner.agent.planner.llm_client import structured_client, tool_client
from mlsec_planner.agent.planner.passage_scorer import PassageScorer, RerankerPassageScorer
from mlsec_planner.agent.planner.prompt_check import validate_prompts
from mlsec_planner.agent.planner.worker_tools import worker_tools
from mlsec_planner.config import ConfigError, Settings
from mlsec_planner.contracts import Source
from mlsec_planner.events import EventSink
from mlsec_planner.llm_replay import RunReplayStore, StagedReplayStore
from mlsec_planner.retrieval.rerank import CrossEncoderReranker
from mlsec_planner.retrieval.strategies import RetrievalDeps
from mlsec_planner.tools.sources.base import SourceClient
from mlsec_planner.tools.sources.factory import SourceInfra, build_infra, build_source_clients

ALL_SOURCES: tuple[Source, ...] = (
    Source.LOCAL_KB,
    Source.ARXIV,
    Source.SEMANTIC_SCHOLAR,
    Source.OPENALEX,
)

logger = logging.getLogger(__name__)


@dataclass
class Wiring:
    deps: GraphDeps
    infra: SourceInfra

    def close(self) -> None:
        """Close the HTTP client and the checkpoint connection; safe to call after a failure."""
        try:
            self.infra.close()
        finally:
            saver = self.deps.checkpointer
            if saver is not None and hasattr(saver, "conn"):
                saver.conn.close()  # type: ignore[attr-defined]


def select_sources(
    clients: dict[Source, SourceClient], names: Sequence[Source] | None
) -> list[SourceClient]:
    """The clients to give the workers, in ALL_SOURCES order (every client if names is None).

    A requested source without a client is an error, never a smaller list (the factory raises
    SourceDisabledError first; this is the guard for any other factory)."""
    if names is None:
        return [clients[s] for s in ALL_SOURCES if s in clients]
    missing = [s for s in names if s not in clients]
    if missing:
        raise ConfigError(
            f"No client for requested source(s): {', '.join(s.value for s in missing)}."
        )
    return [clients[s] for s in ALL_SOURCES if s in set(names)]


def provider(model_id: str) -> str:
    """Provider prefix of an OpenRouter model ID (text before the first "/"), lower case.
    An ID without "/" is its own provider."""
    return model_id.split("/", 1)[0].lower()


def check_critic_provider(settings: Settings, worker_model: str | None = None) -> None:
    """The O3 critic must come from another provider than the planner and the workers (D41).
    `worker_model` is the bake-off override; compared instead of models.main for the workers."""
    models = settings.models
    critic = provider(models.critic)
    others = {
        "models.main": models.main,
        "the literature worker model": worker_model or models.main,
    }
    for label, model in others.items():
        if provider(model) == critic:
            raise ConfigError(
                f"models.critic ({models.critic}) must come from a different provider than "
                f"{label} ({model}). Pick another critic model in config/settings.yaml."
            )


def passage_scorer(settings: Settings, retrieval: RetrievalDeps | None) -> PassageScorer | None:
    """The judge-context scorer, built once per run. With a retrieval whose reranker is
    deliberately off (None) there is no scorer (judge passages by source score, as before)
    and that is logged. With a reranker: its model is shared. Without any retrieval: a new
    local cross-encoder from settings.retrieval. Models load lazily on the first score."""
    if retrieval is None:
        return RerankerPassageScorer(CrossEncoderReranker.from_config(settings.retrieval))
    if retrieval.reranker is None:
        logger.info("Reranker is off: judge passages are chosen by source score (no scorer)")
        return None
    return RerankerPassageScorer(retrieval.reranker)


def build_graph_deps(
    settings: Settings,
    sink: EventSink,
    checkpoint_path: Path,
    retrieval: RetrievalDeps | None,
    *,
    sources: Sequence[Source] | None = None,
    worker_model: str | None = None,
    replay_store: StagedReplayStore | RunReplayStore | None = None,
    infra_factory: Callable[[Settings], SourceInfra] = build_infra,
    clients_factory: Callable[
        [SourceInfra, RetrievalDeps | None, Sequence[Source] | None], dict[Source, SourceClient]
    ] = build_source_clients,
) -> Wiring:
    """GraphDeps for one run. Calls `infra_factory` and `clients_factory` once each.

    `worker_model` replaces the model of the literature workers only (bake-off); planner,
    judge, designer and critic keep the configured models. `replay_store` (record mode, one per
    run, see llm.open_recording_store) receives every recorded LLM answer."""
    validate_prompts()  # fail fast, before any client is built (D39)
    check_critic_provider(settings, worker_model)
    infra = infra_factory(settings)
    try:
        selected = select_sources(clients_factory(infra, retrieval, sources), sources)
        planner_llm = structured_client(settings, "main", replay_store)
        judge_llm = structured_client(settings, "judge", replay_store)
        critic_llm = structured_client(settings, "critic", replay_store)
        scorer = passage_scorer(settings, retrieval)
        worker_llm = tool_client(
            settings, "main", worker_tools(selected), worker_model, replay_store
        )
        deps = GraphDeps(
            planner=PlannerDeps(settings, planner_llm, sink),
            gate1=Gate1Deps(sink),
            literature_worker=LiteratureWorkerDeps(settings, worker_llm, selected, sink),
            merge=MergeDeps(settings, sink),
            judge_context=JudgeContextDeps(settings, sink, scorer),
            judge=JudgeDeps(settings, judge_llm, sink),
            designer=DesignerDeps(settings, planner_llm, sink),  # used when planner.design_enabled
            critic=CriticDeps(settings, critic_llm, sink),  # O3 runs on models.critic (D41)
            gate2=Gate2Deps(sink),
            writer=WriterDeps(settings, sink),
            budget_guard=BudgetGuardDeps(
                settings, sink, worker_llm, judge_llm, designer_llm=planner_llm
            ),
            checkpointer=make_checkpointer(checkpoint_path),
            targeted_search=TargetedSearchDeps(settings, sink, retrieval),
        )
    except BaseException:
        infra.close()
        raise
    return Wiring(deps, infra)
