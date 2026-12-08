"""The one place that builds the planner graph's checkpointers and their serializer.

The serializer allows exactly `contracts.checkpoint_allowlist()` (plus LangGraph's own safe
types), so contract objects come back from a checkpoint as their Pydantic/enum classes.
No other code constructs a serializer: a type missing from `contracts.CHECKPOINT_TYPES` must
fail in the checkpoint tests (run with LANGGRAPH_STRICT_MSGPACK=true), not be patched over
locally.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import aiosqlite
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from mlsec_planner.contracts import checkpoint_allowlist


def _make_serde() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=checkpoint_allowlist())


def make_checkpointer(path: Path) -> SqliteSaver:
    """Open (or create) the SQLite checkpoint database at `path` (sync graph runs).

    The connection allows use from other threads because LangGraph runs sync nodes in a
    thread pool. The caller owns the connection: close it with `saver.conn.close()`.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    saver = SqliteSaver(conn, serde=_make_serde())
    saver.setup()
    return saver


async def make_async_checkpointer(path: Path) -> AsyncSqliteSaver:
    """Open (or create) the SQLite checkpoint database at `path` for async graph runs
    (Chainlit). Same serializer as `make_checkpointer`. The caller owns the connection:
    close it with `await saver.conn.close()`.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = await aiosqlite.connect(path)
    saver = AsyncSqliteSaver(conn, serde=_make_serde())
    await saver.setup()
    return saver
