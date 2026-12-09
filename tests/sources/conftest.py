"""Fixture for the HTTP source tests: a SourceInfra over a scripted MockTransport whose sleep
is a no-op, so retries and rate limits cost no wall time."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from http_fakes import BASE_SETTINGS, Recorder

from mlsec_planner.tools.sources._http import HttpRuntime
from mlsec_planner.tools.sources.factory import SourceInfra, build_infra


@pytest.fixture
def make_infra(tmp_path: Path) -> Iterator[Callable[..., tuple[SourceInfra, Recorder]]]:
    made: list[SourceInfra] = []

    def make(
        respond: Callable[[httpx.Request], httpx.Response],
        *,
        demo_mode: bool = False,
        **settings_update: Any,
    ) -> tuple[SourceInfra, Recorder]:
        paths = BASE_SETTINGS.paths.model_copy(update={"cache_dir": tmp_path / "cache"})
        sources = BASE_SETTINGS.sources.model_copy(update={"demo_mode": demo_mode})
        settings = BASE_SETTINGS.model_copy(
            update={"paths": paths, "sources": sources, **settings_update}
        )
        rec = Recorder(respond)
        infra = build_infra(
            settings,
            transport=httpx.MockTransport(rec),
            runtime=HttpRuntime(sleep=lambda s: None),
            clock=lambda: 0.0,
        )
        made.append(infra)
        return infra, rec

    yield make
    for infra in made:
        infra.close()
