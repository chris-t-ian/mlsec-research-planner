"""Production wiring: sources built once and shared by all workers; infra closed."""

from __future__ import annotations

from pathlib import Path

import contract_factories as f
import planner_fakes as pf
import pytest
from pydantic import SecretStr

from mlsec_planner.agent.planner import routing
from mlsec_planner.agent.planner.wiring import ALL_SOURCES, build_graph_deps
from mlsec_planner.config import Settings
from mlsec_planner.contracts import Source
from mlsec_planner.events import NullSink

SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]


class SpyInfra:
    def __init__(self) -> None:
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


class Spy:
    def __init__(self) -> None:
        self.infra = SpyInfra()
        self.infra_calls = 0
        self.client_calls = 0
        self.clients: dict[Source, pf.FakeSource] = {}
        self.sources_arg: object = "unset"

    def infra_factory(self, settings: Settings) -> SpyInfra:
        self.infra_calls += 1
        return self.infra

    def clients_factory(
        self, infra: object, retrieval: object, sources: object = None
    ) -> dict[Source, pf.FakeSource]:
        assert infra is self.infra
        self.sources_arg = sources
        self.client_calls += 1
        self.clients = {s: pf.FakeSource(s, lambda r: None) for s in ALL_SOURCES}
        return self.clients


def _build(tmp_path: Path, spy: Spy, **kw):  # type: ignore[no-untyped-def]
    return build_graph_deps(
        SETTINGS,
        NullSink(),
        tmp_path / "ck.sqlite",
        None,
        infra_factory=spy.infra_factory,  # type: ignore[arg-type]
        clients_factory=spy.clients_factory,  # type: ignore[arg-type]
        **kw,
    )


def test_three_workers_share_one_set_of_clients(tmp_path: Path) -> None:
    spy = Spy()
    wiring = _build(tmp_path, spy)
    assert spy.infra_calls == 1 and spy.client_calls == 1
    plan = f.research_plan(
        plan=f.plan_out(sub_questions=[f.sub_question(f"q{i}") for i in (1, 2, 3)])
    )
    sends = routing.worker_sends(f.planner_state(plans=[plan], findings=[]), max_tool_calls=3)
    assert len(sends) == 3  # all three run against the one LiteratureWorkerDeps below
    sources = wiring.deps.literature_worker.sources
    assert [s.name for s in sources] == list(ALL_SOURCES)
    for s in sources:
        assert s is spy.clients[s.name]
    # the budget guard sizes tool schemas for the same four sources
    schemas = wiring.deps.budget_guard.worker_llm.tool_schemas_json
    assert all(f"search_{s.value}" in schemas for s in ALL_SOURCES)
    wiring.close()
    assert spy.infra.closed == 1


def test_sources_option_restricts_clients(tmp_path: Path) -> None:
    spy = Spy()
    wiring = _build(tmp_path, spy, sources=[Source.LOCAL_KB])
    assert [s.name for s in wiring.deps.literature_worker.sources] == [Source.LOCAL_KB]
    wiring.close()


def test_infra_closed_when_clients_fail(tmp_path: Path) -> None:
    spy = Spy()

    def boom(infra: object, retrieval: object, sources: object) -> dict[Source, pf.FakeSource]:
        raise RuntimeError("x")

    with pytest.raises(RuntimeError):
        build_graph_deps(
            SETTINGS,
            NullSink(),
            tmp_path / "c.sqlite",
            None,
            infra_factory=spy.infra_factory,  # type: ignore[arg-type]
            clients_factory=boom,  # type: ignore[arg-type]
        )
    assert spy.infra.closed == 1


def test_sources_are_passed_through_to_the_clients_factory(tmp_path: Path) -> None:
    spy = Spy()
    _build(tmp_path, spy, sources=[Source.LOCAL_KB]).close()
    assert spy.sources_arg == [Source.LOCAL_KB]
    spy2 = Spy()
    _build(tmp_path, spy2).close()
    assert spy2.sources_arg is None


def test_requested_disabled_source_raises_friendly_error_and_closes(tmp_path: Path) -> None:
    from mlsec_planner.tools.sources.factory import SourceDisabledError, build_source_clients

    spy = Spy()
    assert not SETTINGS.sources.semantic_scholar.enabled

    def real_factory(infra: object, retrieval: object, sources: object) -> dict:  # type: ignore[type-arg]
        return build_source_clients(SpyInfraWithSettings(), retrieval, sources)  # type: ignore[arg-type]

    with pytest.raises(SourceDisabledError, match="semantic_scholar"):
        build_graph_deps(
            SETTINGS,
            NullSink(),
            tmp_path / "d.sqlite",
            None,
            sources=[Source.LOCAL_KB, Source.SEMANTIC_SCHOLAR],
            infra_factory=spy.infra_factory,  # type: ignore[arg-type]
            clients_factory=real_factory,  # type: ignore[arg-type]
        )
    assert spy.infra.closed == 1


class SpyInfraWithSettings:
    settings = SETTINGS


def test_select_sources_never_returns_a_smaller_list() -> None:
    from mlsec_planner.agent.planner.wiring import select_sources
    from mlsec_planner.config import ConfigError

    clients = {Source.LOCAL_KB: pf.FakeSource(Source.LOCAL_KB, lambda r: None)}
    with pytest.raises(ConfigError, match="arxiv"):
        select_sources(clients, [Source.LOCAL_KB, Source.ARXIV])  # type: ignore[arg-type]


def _models(**over: str):  # type: ignore[no-untyped-def]
    return SETTINGS.model_copy(update={"models": SETTINGS.models.model_copy(update=over)})


def test_critic_provider_must_differ_from_main(tmp_path: Path) -> None:
    from mlsec_planner.config import ConfigError

    spy = Spy()
    same = _models(critic=SETTINGS.models.main)
    with pytest.raises(ConfigError, match=r"models\.critic"):
        build_graph_deps(
            same,
            NullSink(),
            tmp_path / "e.sqlite",
            None,
            infra_factory=spy.infra_factory,  # type: ignore[arg-type]
            clients_factory=spy.clients_factory,  # type: ignore[arg-type]
        )
    assert spy.infra_calls == 0  # fails before any client is built


def test_provider_prefix_is_case_insensitive_and_handles_no_slash() -> None:
    from mlsec_planner.agent.planner.wiring import check_critic_provider, provider
    from mlsec_planner.config import ConfigError

    assert provider("Google/Gemini-X") == "google"
    assert provider("standalone-model") == "standalone-model"
    main = SETTINGS.models.main
    upper = main.split("/", 1)[0].upper() + "/" + main.split("/", 1)[1]
    with pytest.raises(ConfigError, match=r"models\.critic"):
        check_critic_provider(_models(critic=upper))
    # an ID with no "/" clashes only with an identical ID
    check_critic_provider(_models(critic="solo"), worker_model="other")
    with pytest.raises(ConfigError, match="worker"):
        check_critic_provider(_models(critic="solo"), worker_model="SOLO")


def test_critic_provider_must_differ_from_worker_override(tmp_path: Path) -> None:
    from mlsec_planner.config import ConfigError

    spy = Spy()
    worker = "google/some-other-model"
    with pytest.raises(ConfigError, match="worker"):
        build_graph_deps(
            SETTINGS,
            NullSink(),
            tmp_path / "f.sqlite",
            None,
            worker_model=worker,
            infra_factory=spy.infra_factory,  # type: ignore[arg-type]
            clients_factory=spy.clients_factory,  # type: ignore[arg-type]
        )


def test_o3_uses_the_critic_model_not_the_judge_model(tmp_path: Path) -> None:
    critic = "google/test-critic-20260101"
    models = SETTINGS.models
    prices = {**models.prices, critic: models.prices[models.judge]}
    settings = _models(critic=critic, prices=prices)  # type: ignore[arg-type]
    spy = Spy()
    wiring = build_graph_deps(
        settings,
        NullSink(),
        tmp_path / "g.sqlite",
        None,
        infra_factory=spy.infra_factory,  # type: ignore[arg-type]
        clients_factory=spy.clients_factory,  # type: ignore[arg-type]
    )
    assert wiring.deps.critic.llm.model == critic
    assert wiring.deps.judge.llm.model == models.judge
    wiring.close()


def test_committed_settings_build_a_graph_through_the_real_wiring(tmp_path: Path) -> None:
    """settings.yaml as committed (design_enabled true): wiring passes designer_llm, so
    build_graph accepts it. Real LLM client objects are built, none is called."""
    from mlsec_planner.agent.planner.builder import build_graph

    assert SETTINGS.planner.design_enabled
    spy = Spy()
    wiring = _build(tmp_path, spy)
    try:
        assert wiring.deps.budget_guard.designer_llm is not None
        graph = build_graph(wiring.deps)
        assert {"designer", "critic", "gate2"} <= set(graph.get_graph().nodes)
    finally:
        wiring.close()
