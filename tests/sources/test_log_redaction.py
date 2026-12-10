"""The source layer keeps API keys out of httpx/httpcore logs, whatever the logging setup.

No test here calls configure_logging; levels are set explicitly so the result does not
depend on which other test ran first.
"""

from __future__ import annotations

import logging
from typing import Any

import pytest
from http_fakes import json_response
from pydantic import SecretStr

from mlsec_planner.contracts import Source
from mlsec_planner.tools.sources._http import (
    SecretRedactingFilter,
    install_secret_redaction,
    redact,
)
from mlsec_planner.tools.sources.factory import http_deps
from mlsec_planner.tools.sources.openalex import OpenAlexClient

KEY = "oa-secret-key-987"
LOGGERS = ("httpx", "httpcore", "httpcore.http11", "httpcore.connection")


def _assert_clean(caplog: pytest.LogCaptureFixture) -> None:
    assert caplog.records
    for rec in caplog.records:
        assert KEY not in rec.getMessage(), rec.getMessage()
        assert KEY not in str(rec.msg)
        assert KEY not in str(rec.args)


def test_key_absent_from_every_record_at_debug(
    make_infra: Any, caplog: pytest.LogCaptureFixture
) -> None:
    infra, rec = make_infra(
        lambda r: json_response({"results": [], "meta": {"count": 0}}),
        openalex_api_key=SecretStr(KEY),
    )
    client = OpenAlexClient(http_deps(infra, Source.OPENALEX))
    for name in LOGGERS:
        logging.getLogger(name).setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)
    from mlsec_planner.contracts import SearchRequest

    client.search(SearchRequest(query="membership inference"))
    assert rec.requests and rec.requests[0].url.params.get("api_key") == KEY  # key was sent
    # httpcore is not used by MockTransport: emit records shaped like its own.
    logging.getLogger("httpcore.http11").debug(
        "send_request_headers.started request=<Request [b'GET']> url=%s",
        f"https://x/?api_key={KEY}",
    )
    logging.getLogger("httpcore.connection").debug("headers [(b'x-api-key', b'%s')]", KEY)
    logging.getLogger("httpx").info(
        "HTTP Request: GET %s", f"https://x/works?api_key={KEY}&per_page=5"
    )
    _assert_clean(caplog)
    assert any("api_key=***" in r.getMessage() for r in caplog.records)


def test_install_is_idempotent() -> None:
    install_secret_redaction()
    install_secret_redaction()
    for name in LOGGERS:
        n = sum(isinstance(f, SecretRedactingFilter) for f in logging.getLogger(name).filters)
        assert n == 1


@pytest.mark.parametrize(
    "text",
    [
        f"GET https://a/b?q=x&api_key={KEY}&z=1",
        f"GET https://a/b?key={KEY}",
        f"headers [(b'x-api-key', b'{KEY}')]",
        f"{{'x-api-key': '{KEY}'}}",
    ],
)
def test_redact_masks_secret(text: str) -> None:
    assert KEY not in redact(text)


def test_redact_keeps_other_params() -> None:
    assert redact("GET https://a/b?q=x&api_key=k&z=1") == "GET https://a/b?q=x&api_key=***&z=1"
