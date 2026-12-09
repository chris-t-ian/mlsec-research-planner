"""Persistent cache of raw HTTP response bodies for the literature sources (SQLite).

Key = (source, normalised request): method, URL without query string, and the query
parameters sorted, with secret parameters (API keys) removed. Stored: the raw body, the
status code, the normalised request (secret-free, for inspection) and the fetch time.
Raw bodies, not parsed SearchResponses: a parser fix applies to cached data too.

Demo mode reads only from this cache (tools.sources._http.HttpFetcher).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from mlsec_planner.contracts import Source

# Query parameters never part of a key or stored (compared case-insensitively).
SECRET_PARAMS = frozenset({"api_key", "apikey", "key", "x-api-key", "token", "access_token"})

ParamValue = str | int | float | bool
Params = Mapping[str, ParamValue | Sequence[ParamValue]]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS responses (
    source     TEXT NOT NULL,
    key        TEXT NOT NULL,
    request    TEXT NOT NULL,
    status     INTEGER NOT NULL,
    body       TEXT NOT NULL,
    fetched_at REAL NOT NULL,
    PRIMARY KEY (source, key)
)
"""


def strip_secrets(params: Params) -> list[tuple[str, str]]:
    """Params as sorted (name, value) pairs without secret parameters; lists are expanded."""
    out: list[tuple[str, str]] = []
    for name, value in params.items():
        if name.lower() in SECRET_PARAMS:
            continue
        values = value if isinstance(value, list | tuple) else [value]
        out.extend((name, str(v)) for v in values)
    return sorted(out)


def normalise_request(method: str, url: str, params: Params) -> str:
    """Canonical, secret-free text of a request (JSON)."""
    base = url.split("?", 1)[0].rstrip("/")
    return json.dumps(
        {"method": method.upper(), "url": base, "params": strip_secrets(params)},
        separators=(",", ":"),
        ensure_ascii=False,
    )


@dataclass(frozen=True)
class CachedResponse:
    body: str
    status: int
    fetched_at: float  # unix seconds


class ResponseCache:
    """SQLite cache of raw response bodies. Thread-safe (one connection per operation)."""

    def __init__(self, path: Path, now: Callable[[], float] = time.time) -> None:
        self.path = path
        self._now = now
        self._lock = threading.Lock()
        self._ready = False

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if not self._ready:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with closing(sqlite3.connect(self.path)) as conn, conn:
                    conn.execute(_SCHEMA)
                self._ready = True
        with closing(sqlite3.connect(self.path, timeout=10)) as conn, conn:
            yield conn

    @staticmethod
    def key(source: Source, method: str, url: str, params: Params) -> str:
        request = normalise_request(method, url, params)
        return hashlib.sha256(f"{source.value}\n{request}".encode()).hexdigest()

    def get(
        self, source: Source, key: str, max_age_s: float | None = None
    ) -> CachedResponse | None:
        """The cached response, or None on a miss or if older than `max_age_s` (None = any)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT body, status, fetched_at FROM responses WHERE source = ? AND key = ?",
                (source.value, key),
            ).fetchone()
        if row is None:
            return None
        hit = CachedResponse(body=row[0], status=row[1], fetched_at=row[2])
        if max_age_s is not None and self._now() - hit.fetched_at > max_age_s:
            return None
        return hit

    def put(
        self,
        source: Source,
        key: str,
        request: str,
        body: str,
        status: int = 200,
    ) -> None:
        """Store a successful raw response. `request` must be the secret-free normalised text
        (normalise_request); non-2xx responses are refused."""
        if not 200 <= status < 300:
            raise ValueError("only successful responses are cached")
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO responses VALUES (?, ?, ?, ?, ?, ?)",
                (source.value, key, request, status, body, self._now()),
            )

    def __len__(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM responses").fetchone()[0])


__all__ = ["CachedResponse", "ResponseCache", "normalise_request", "strip_secrets"]
