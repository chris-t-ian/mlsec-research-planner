"""Record/replay store for LLM responses (demo mode): key, serialisation and SQLite store.

Pure helpers, no network and no LangChain model. The chat model that uses them is
``llm.ReplayChatOpenAI``. The store holds raw model responses only (never the API key,
request headers or prompt text; the key is a hash of the request).
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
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


class ReplayStore:
    """SQLite store, one row per request key. One short-lived connection per operation:
    safe across threads, a write is one atomic statement (WAL, busy timeout)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def _connect(self, *, create: bool) -> sqlite3.Connection:
        if create:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30)
        if create:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(_SCHEMA)
        return conn

    def get(self, key: str) -> AIMessage | None:
        if not self.path.exists():
            return None
        with closing(self._connect(create=False)) as conn:
            try:
                row = conn.execute(
                    "SELECT message FROM llm_replay WHERE key = ?", (key,)
                ).fetchone()
            except sqlite3.OperationalError:  # file without the table: nothing recorded
                return None
        return load_message(row[0]) if row else None

    def put(self, key: str, model: str, role: str | None, message: AIMessage) -> None:
        usage = message.usage_metadata or {}
        with closing(self._connect(create=True)) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO llm_replay VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    key,
                    model,
                    role,
                    dump_message(message),
                    int(usage.get("input_tokens") or 0),
                    int(usage.get("output_tokens") or 0),
                    int(usage.get("total_tokens") or 0),
                    datetime.now(UTC).isoformat(timespec="seconds"),
                ),
            )

    def entries(self) -> list[ReplayEntry]:
        """Metadata of every row (no message text)."""
        if not self.path.exists():
            return []
        with closing(self._connect(create=False)) as conn:
            try:
                rows = conn.execute(
                    "SELECT key, model, role, created_at, input_tokens, output_tokens, "
                    "total_tokens FROM llm_replay ORDER BY created_at, key"
                ).fetchall()
            except sqlite3.OperationalError:
                return []
        return [ReplayEntry(*r) for r in rows]
