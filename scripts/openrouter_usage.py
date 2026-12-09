"""Print OpenRouter credit usage (GET /api/v1/key). Free call, no tokens spent.

    uv run python scripts/openrouter_usage.py

Prints only usage, limit and limit_remaining. The API key comes from the settings loader and
is never printed, logged or put into an error message.
"""

from __future__ import annotations

import logging
import sys
import time
from collections.abc import Callable
from typing import Any

import httpx
from tenacity import (
    Retrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from mlsec_planner.config import ConfigError, get_settings

logger = logging.getLogger("openrouter_usage")

KEY_URL = "https://openrouter.ai/api/v1/key"
TIMEOUT_S = 15.0
ATTEMPTS = 3


class UsageError(Exception):
    """Friendly, key-free failure of the usage call."""


class _Retryable(Exception):
    pass


def _is_retryable(exc: BaseException) -> bool:
    return isinstance(exc, _Retryable)


def fetch_usage(
    api_key: str,
    *,
    client: httpx.Client | None = None,
    url: str = KEY_URL,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """`usage`, `limit` and (if present) `limit_remaining` of the key. 429, 5xx and timeouts
    are retried with exponential backoff and jitter; everything else raises UsageError whose
    message never contains the key."""
    http = client or httpx.Client(timeout=TIMEOUT_S)

    def attempt() -> dict[str, Any]:
        try:
            resp = http.get(url, headers={"Authorization": f"Bearer {api_key}"})
        except httpx.TimeoutException:
            raise _Retryable("timeout") from None
        except httpx.HTTPError:
            raise _Retryable("network error") from None
        if resp.status_code in (401, 403):
            raise UsageError(f"OpenRouter rejected the API key (HTTP {resp.status_code}).")
        if resp.status_code == 429 or resp.status_code >= 500:
            raise _Retryable(f"HTTP {resp.status_code}")
        if resp.status_code != 200:
            raise UsageError(f"Unexpected answer from OpenRouter (HTTP {resp.status_code}).")
        try:
            data = resp.json()["data"]
            out = {"usage": data["usage"], "limit": data.get("limit")}
        except (ValueError, KeyError, TypeError):
            raise UsageError("OpenRouter returned an unexpected response body.") from None
        if data.get("limit_remaining") is not None:
            out["limit_remaining"] = data["limit_remaining"]
        return out

    try:
        for retry in Retrying(
            retry=retry_if_exception(_is_retryable),
            stop=stop_after_attempt(ATTEMPTS),
            wait=wait_exponential_jitter(initial=1, max=8),
            sleep=sleep,
            reraise=True,
        ):
            with retry:
                return attempt()
    except _Retryable as exc:
        raise UsageError(
            f"OpenRouter is not reachable right now ({exc}); try again later."
        ) from None
    finally:
        if client is None:
            http.close()
    raise AssertionError("unreachable")  # pragma: no cover


def main(client: httpx.Client | None = None, sleep: Callable[[float], None] = time.sleep) -> int:
    try:
        settings = get_settings()
    except ConfigError as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        return 2
    secret = settings.openrouter_api_key
    if secret is None or not secret.get_secret_value():
        print("OPENROUTER_API_KEY is not set (see .env.example).", file=sys.stderr)
        return 2
    try:
        info = fetch_usage(secret.get_secret_value(), client=client, sleep=sleep)
    except UsageError as exc:
        logger.warning("usage check failed: %s", exc)
        print(f"Usage check failed: {exc}", file=sys.stderr)
        return 1
    for name, value in info.items():
        print(f"{name}: {value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
