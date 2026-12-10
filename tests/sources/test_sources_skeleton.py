"""Every source client satisfies the SourceClient protocol, in Source order (all four are
implemented; their behaviour is tested per source). No network: the transport fails every
request.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from http_fakes import all_enabled
from pydantic import SecretStr

from mlsec_planner.config import Settings
from mlsec_planner.contracts import Source
from mlsec_planner.tools.sources.base import SourceClient
from mlsec_planner.tools.sources.factory import SourceInfra, build_infra, build_source_clients

SETTINGS = all_enabled(Settings(_env_file=None, openrouter_api_key=SecretStr("test-key")))  # type: ignore[call-arg]


def _no_network(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"unit tests must not touch the network: {request.url}")


@pytest.fixture
def infra(tmp_path: Path) -> Iterator[SourceInfra]:
    paths = SETTINGS.paths.model_copy(update={"cache_dir": tmp_path / "cache"})
    settings = SETTINGS.model_copy(update={"paths": paths})
    infra = build_infra(settings, transport=httpx.MockTransport(_no_network))
    yield infra
    infra.close()


def _clients(infra: SourceInfra) -> list[SourceClient]:
    return list(build_source_clients(infra, retrieval=None).values())


def test_clients_satisfy_protocol(infra: SourceInfra) -> None:
    clients = _clients(infra)
    assert all(isinstance(c, SourceClient) for c in clients)
    assert [c.name for c in clients] == list(Source)
