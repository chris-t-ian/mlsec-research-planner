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

    def infra_factory(self, settings: Settings) -> SpyInfra:
        self.infra_calls += 1
        return self.infra

    def clients_factory(self, infra: object, retrieval: object) -> dict[Source, pf.FakeSource]:
        assert infra is self.infra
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

    def boom(infra: object, retrieval: object) -> dict[Source, pf.FakeSource]:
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
