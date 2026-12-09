"""Offline fakes for the HTTP source tests (imported by name; tests/ dirs are on sys.path)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from mlsec_planner.config import Settings

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "sources"
BASE_SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]


class Recorder:
    """MockTransport handler: answers with `respond(request)` and records every request."""

    def __init__(self, respond: Callable[[httpx.Request], httpx.Response]) -> None:
        self.respond = respond
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.respond(request)


def json_response(data: Any, status: int = 200, **headers: str) -> httpx.Response:
    return httpx.Response(status, text=json.dumps(data), headers=headers)


def recorded(name: str) -> str:
    """Body of a recorded fixture (scripts/record_source_fixtures.py); skip if not recorded."""
    path = FIXTURES / name
    if not path.exists():
        pytest.skip(f"recorded fixture {name} not present (run scripts/record_source_fixtures.py)")
    return path.read_text(encoding="utf-8")
