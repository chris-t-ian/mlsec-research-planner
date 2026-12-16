"""Record/replay store for LLM responses (demo mode): key, serialisation and SQLite store.

Pure helpers, no network and no LangChain model. The chat model that uses them is
``llm.ReplayChatOpenAI``. The store holds raw model responses only (never the API key,
request headers or prompt text; the key is a hash of the request).
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import re
import sqlite3
import threading
import time
from collections.abc import Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    message_to_dict,
)
from langchain_core.messages.utils import messages_from_dict

logger = logging.getLogger(__name__)

ReplayMode = Literal["off", "record", "replay"]

STORE_FILE = "llm_replay.sqlite3"

# Per-request random boundary of untrusted blocks (generation.prompts.new_boundary, 8 hex
# chars): `<<SRC-<hex>` / `<<END-<hex>`. Random on purpose (security), so the key ignores it.
_BOUNDARY = re.compile(r"(<<(?:SRC|END)-)[0-9a-f]{8,}")


def _normalise(text: str) -> str:
    return _BOUNDARY.sub(r"\1BOUNDARY", text)


def _canonical_content(content: Any) -> Any:
    """Message content with per-request random boundaries replaced by a constant."""
    if isinstance(content, str):
        return _normalise(content)
    return json.loads(_normalise(json.dumps(content, sort_keys=True, default=str)))


def canonical_message(message: BaseMessage) -> dict[str, Any]:
    """Role, content, tool calls and tool-call id only: ids, usage and response metadata of
    a message differ between a recorded and a replayed run and are not part of the request."""
    out: dict[str, Any] = {
        "role": message.type,
        "content": _canonical_content(message.content),
    }
    name = getattr(message, "name", None)
    if name:
        out["name"] = name
    if isinstance(message, AIMessage) and message.tool_calls:
        out["tool_calls"] = [
            {"name": c["name"], "args": c["args"], "id": c.get("id")} for c in message.tool_calls
        ]
    tool_call_id = getattr(message, "tool_call_id", None)
    if tool_call_id:
        out["tool_call_id"] = tool_call_id
    return out


def request_key(
    model: str,
    messages: Sequence[BaseMessage],
    params: Mapping[str, Any],
    contracts_version: str,
) -> str:
    """sha256 over a canonical JSON of the request.

    `params` carries everything else that shapes the answer: bound tools / structured-output
    schema, tool_choice, temperature, max_tokens, stop, extra body. Different input, different
    key.
    """
    payload = {
        "model": model,
        "messages": [canonical_message(m) for m in messages],
        "params": params,
        "contracts_version": contracts_version,
    }
    text = json.dumps(payload, sort_keys=True, ensure_ascii=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# response_metadata keys that are stored; anything else (headers, echoed request data) is dropped.
RESPONSE_METADATA_ALLOWED = frozenset(
    {
        "model_name",
        "model",
        "finish_reason",
        "system_fingerprint",
        "id",
        "service_tier",
        "model_provider",
        "token_usage",
    }
)


def dump_message(message: AIMessage) -> str:
    """The message as JSON; response_metadata is reduced to RESPONSE_METADATA_ALLOWED."""
    meta = {
        k: v for k, v in (message.response_metadata or {}).items() if k in RESPONSE_METADATA_ALLOWED
    }
    return json.dumps(
        message_to_dict(message.model_copy(update={"response_metadata": meta})), default=str
    )


def load_message(text: str) -> AIMessage:
    msg = messages_from_dict([json.loads(text)])[0]
    if not isinstance(msg, AIMessage):
        raise ValueError("stored response is not an assistant message")
    return msg


def free_copy(message: AIMessage) -> AIMessage:
    """The recorded answer as replayed: same content and tool calls, usage reported as zero
    (a replayed call costs nothing; the recorded usage stays in the store)."""
    meta = dict(message.response_metadata or {})
    meta.pop("token_usage", None)
    return message.model_copy(update={"usage_metadata": None, "response_metadata": meta})


@dataclass(frozen=True)
class ReplayEntry:
    key: str
    model: str
    role: str | None
    created_at: str
    input_tokens: int
    output_tokens: int
    total_tokens: int


_SCHEMA = """
CREATE TABLE IF NOT EXISTS llm_replay (
    key TEXT PRIMARY KEY,
    model TEXT NOT NULL,
    role TEXT,
    message TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
)
"""


class ReplayStoreError(RuntimeError):
    """A store write failed after all retries (e.g. the file stayed locked). Never a silent
    drop: the caller sees it and decides."""


# Process-wide: one lock per store file serialises writes of all ReplayStore instances on
# that file; the init set records files whose WAL mode and schema are set up already.
_GUARD = threading.Lock()
_WRITE_LOCKS: dict[str, threading.Lock] = {}
_INITIALISED: set[str] = set()


def _is_locked(exc: sqlite3.OperationalError) -> bool:
    text = str(exc).lower()
    return "locked" in text or "busy" in text


class ReplayStore:
    """SQLite store, one row per request key. Short-lived connections, safe across threads
    and processes. A write is one atomic statement, serialised per file within the process
    (writers never contend), retried with backoff when another process holds the lock, and
    finally raises :class:`ReplayStoreError`. WAL mode and the schema are set up once per
    file and process (the journal-mode switch needs an exclusive lock and ignores the busy
    timeout, so it is retried too)."""

    def __init__(
        self,
        path: Path,
        *,
        busy_timeout_s: float = 30.0,
        retries: int = 6,
        backoff_s: float = 0.05,
    ) -> None:
        self.path = Path(path)
        self.busy_timeout_s = busy_timeout_s
        self.retries = retries
        self.backoff_s = backoff_s
        self._id = str(self.path.resolve())

    def _write_lock(self) -> threading.Lock:
        with _GUARD:
            return _WRITE_LOCKS.setdefault(self._id, threading.Lock())

    def _retrying(self, fn: Any) -> Any:
        for attempt in range(self.retries + 1):
            try:
                return fn()
            except sqlite3.OperationalError as exc:
                if not _is_locked(exc):
                    raise
                if attempt == self.retries:
                    raise ReplayStoreError(
                        f"replay store {self.path.name} stayed locked after "
                        f"{self.retries + 1} attempts"
                    ) from exc
                time.sleep(self.backoff_s * 2**attempt * (0.5 + random.random()))
        raise AssertionError("unreachable")  # pragma: no cover

    def _init(self) -> None:
        """WAL and schema, once per file and process; caller holds the write lock."""
        if self._id in _INITIALISED and self.path.exists():
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)

        def setup() -> None:
            with closing(sqlite3.connect(self.path, timeout=self.busy_timeout_s)) as conn:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute(_SCHEMA)
                conn.commit()

        self._retrying(setup)
        _INITIALISED.add(self._id)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=self.busy_timeout_s)

    def get(self, key: str) -> AIMessage | None:
        if not self.path.exists():
            return None
        with closing(self._connect()) as conn:
            try:
                row = conn.execute(
                    "SELECT message FROM llm_replay WHERE key = ?", (key,)
                ).fetchone()
            except sqlite3.OperationalError:  # file without the table: nothing recorded
                return None
        return load_message(row[0]) if row else None

    @staticmethod
    def _row(key: str, model: str, role: str | None, message: AIMessage) -> tuple[Any, ...]:
        usage = message.usage_metadata or {}
        return (
            key,
            model,
            role,
            dump_message(message),
            int(usage.get("input_tokens") or 0),
            int(usage.get("output_tokens") or 0),
            int(usage.get("total_tokens") or 0),
            datetime.now(UTC).isoformat(timespec="seconds"),
        )

    def put(self, key: str, model: str, role: str | None, message: AIMessage) -> None:
        self.put_many([(key, model, role, message)])

    def put_many(self, items: Sequence[tuple[str, str, str | None, AIMessage]]) -> None:
        """All rows in ONE transaction (same write lock, retry and ReplayStoreError as `put`):
        on failure nothing is written. Same key twice: the last one wins."""
        rows = [self._row(*item) for item in items]
        if not rows:
            return

        def write() -> None:
            with closing(self._connect()) as conn, conn:
                conn.executemany(
                    "INSERT OR REPLACE INTO llm_replay VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows
                )

        try:
            with self._write_lock():
                self._init()
                self._retrying(write)
        except ReplayStoreError as exc:
            raise ReplayStoreError(f"{exc} (while writing {len(rows)} entries)") from exc

    def entries(self) -> list[ReplayEntry]:
        """Metadata of every row (no message text)."""
        if not self.path.exists():
            return []
        with closing(self._connect()) as conn:
            try:
                rows = conn.execute(
                    "SELECT key, model, role, created_at, input_tokens, output_tokens, "
                    "total_tokens FROM llm_replay ORDER BY created_at, key"
                ).fetchall()
            except sqlite3.OperationalError:
                return []
        return [ReplayEntry(*r) for r in rows]


def occurrence_key(base_key: str, n: int) -> str:
    """Key of the n-th identical request within one run: n = 1 is the base key itself (so
    first-use recordings stay valid), n >= 2 is sha256(base + "#" + n)."""
    if n <= 1:
        return base_key
    return hashlib.sha256(f"{base_key}#{n}".encode()).hexdigest()


class _Occurrences:
    """Per-run count of answered requests per base key. Updates are under a lock. Two parallel
    identical requests of one run may both see the same occurrence number (accepted edge case:
    not engineered for)."""

    def __init__(self) -> None:
        self._counts_lock = threading.Lock()
        self._counts: dict[str, int] = {}

    def next_key(self, base_key: str) -> str:
        with self._counts_lock:
            return occurrence_key(base_key, self._counts.get(base_key, 0) + 1)

    def answered(self, base_key: str) -> None:
        with self._counts_lock:
            self._counts[base_key] = self._counts.get(base_key, 0) + 1


class RunReplayStore:
    """The store of ONE run, in record or replay mode: wraps a :class:`ReplayStore` (replay)
    or a :class:`StagedReplayStore` (record) and addresses it by occurrence key, so the n-th
    identical request of this run maps to the n-th recorded answer. The counter advances
    only when an answer was obtained (record: after a successful `put`, replay: after a hit),
    so a failed provider attempt does not shift later keys. Never share one between runs; the
    store=None path of the model factories is unchanged (plain request keys)."""

    def __init__(self, inner: ReplayStore | StagedReplayStore) -> None:
        self.inner = inner
        self._occ = _Occurrences()

    def get(self, key: str) -> AIMessage | None:
        hit = self.inner.get(self._occ.next_key(key))
        if hit is not None:
            self._occ.answered(key)
        return hit

    def put(self, key: str, model: str, role: str | None, message: AIMessage) -> None:
        self.inner.put(self._occ.next_key(key), model, role, message)
        self._occ.answered(key)

    def __len__(self) -> int:
        return len(self.inner) if isinstance(self.inner, StagedReplayStore) else 0


@dataclass(frozen=True)
class _Staged:
    key: str
    model: str
    role: str | None
    message: AIMessage


class StagedReplayStore:
    """In-memory buffer owned by ONE recording run, in front of a shared :class:`ReplayStore`.

    `put` only buffers (same key twice: the last answer wins, as with INSERT OR REPLACE).
    Nothing reaches the shared store until :func:`commit_staged` is called for a run that
    ended in a state the demo can replay end to end, so a failed run cannot overwrite a
    working recording. `get` reads the buffer first, then the shared store.
    """

    def __init__(self, target: ReplayStore) -> None:
        self.target = target
        self._lock = threading.Lock()
        self._entries: dict[str, _Staged] = {}

    def put(self, key: str, model: str, role: str | None, message: AIMessage) -> None:
        with self._lock:
            self._entries[key] = _Staged(key, model, role, message)

    def get(self, key: str) -> AIMessage | None:
        with self._lock:
            staged = self._entries.get(key)
        return staged.message if staged is not None else self.target.get(key)

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def _drain(self) -> list[_Staged]:
        with self._lock:
            entries = list(self._entries.values())
            self._entries.clear()
        return entries


def commit_staged(store: StagedReplayStore | RunReplayStore, *, completed: bool) -> int:
    """Write the run's buffered entries to the shared store if `completed`, else discard them.

    A RunReplayStore is unwrapped; one around a plain ReplayStore (replay mode) has nothing to
    commit and returns 0.

    Returns the number of entries written (0 when discarded). A discard logs one WARNING with
    the count only (no keys, no message content). Writes use ReplayStore.put, so the WAL,
    write lock, retry and ReplayStoreError behaviour is unchanged; an error propagates.
    """
    if isinstance(store, RunReplayStore):
        if not isinstance(store.inner, StagedReplayStore):
            return 0
        store = store.inner
    entries = store._drain()
    if not completed:
        if entries:
            logger.warning(
                "Recording run did not complete: discarded %d staged LLM entries; "
                "the shared replay store is unchanged.",
                len(entries),
            )
        return 0
    store.target.put_many([(e.key, e.model, e.role, e.message) for e in entries])
    return len(entries)
