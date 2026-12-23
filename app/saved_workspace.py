"""Saved copy of a run's workspace panel, so a chat reopened from the history shows its own card.

The live panel is one side element per browser session (``panel_render.ChainlitPanel``); it is
never stored, so a reopened chat (read-only history) had no panel, and the sidebar kept showing
the run that was open in the session. Chainlit 2.12.0 stores elements only through a file
storage backend, which this app has none of. So the app writes the snapshot itself:

- one history-only message per run (``SAVED_LINE``, never sent to the live chat) and
- one ``Workspace`` custom element (display "side", the current ``PanelView`` props) for it.

The history view of Chainlit turns the element's name in its message into a link that opens
the element in the sidebar. Both rows have fixed ids per run: each save (at each gate and at
the run end) overwrites them, and the message moves to the time of the newest save.

``PlannerDataLayer`` adds the element upsert and decodes stored props on load (the base class
returns them as a JSON string, which the custom element cannot render). Saving never breaks
a run: without a websocket session, a thread or this data layer it does nothing; failures are
logged without content.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from chainlit.config import config
from chainlit.context import context
from chainlit.data import get_data_layer
from chainlit.data.sql_alchemy import SQLAlchemyDataLayer
from chainlit.session import WebsocketSession
from panel_model import PanelView
from panel_render import ELEMENT_NAME

logger = logging.getLogger("app.saved_workspace")

# The history view links every occurrence of the element name, so it appears exactly once.
SAVED_LINE = f"Open the saved {ELEMENT_NAME} of this run."

_NAMESPACE = uuid.UUID("5d0c1b2e-8f3a-4c55-9a51-2f6f3b0e7a10")


def saved_ids(run_id: str) -> tuple[str, str]:
    """(message id, element id) of one run's saved workspace."""
    return (
        str(uuid.uuid5(_NAMESPACE, f"{run_id}:message")),
        str(uuid.uuid5(_NAMESPACE, f"{run_id}:element")),
    )


def _decode_props(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except ValueError:
        return {}


class PlannerDataLayer(SQLAlchemyDataLayer):
    """SQLAlchemy data layer plus the saved-workspace element (no file storage needed)."""

    async def get_all_user_threads(
        self, user_id: str | None = None, thread_id: str | None = None
    ) -> Any:
        threads = await super().get_all_user_threads(user_id=user_id, thread_id=thread_id)
        for thread in threads or []:
            for element in thread.get("elements") or []:
                element["props"] = _decode_props(element.get("props"))
        return threads

    async def upsert_props_element(self, element: dict[str, Any]) -> None:
        """Insert or replace one element row whose content is its props (no file upload)."""
        row = {k: v for k, v in element.items() if v is not None}
        row["props"] = json.dumps(row.get("props") or {}, ensure_ascii=False)
        columns = ", ".join(f'"{c}"' for c in row)
        values = ", ".join(f":{c}" for c in row)
        updates = ", ".join(f'"{c}" = :{c}' for c in row if c != "id")
        query = (
            f"INSERT INTO elements ({columns}) VALUES ({values}) "
            f"ON CONFLICT (id) DO UPDATE SET {updates};"
        )
        await self.execute_sql(query=query, parameters=row)


def saved_rows(
    view: PanelView, run_id: str, thread_id: str, now: str, author: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """(step dict, element dict) of the snapshot; pure, for tests."""
    message_id, element_id = saved_ids(run_id)
    step = {
        "id": message_id,
        "threadId": thread_id,
        "parentId": None,
        "name": author,  # the author of every other message (config ui.name)
        "type": "assistant_message",
        "output": SAVED_LINE,
        "createdAt": now,
        "start": now,
        "end": now,
        "streaming": False,
        "isError": False,
        "waitForAnswer": False,
        "language": None,
        "metadata": {},
    }
    element = {
        "id": element_id,
        "threadId": thread_id,
        "type": "custom",
        "name": ELEMENT_NAME,
        "display": "side",
        "forId": message_id,
        "mime": "application/json",
        "props": view.to_props(),
    }
    return step, element


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


async def save_workspace(view: PanelView | None, run_id: str) -> bool:
    """Store the snapshot of ``view`` in the current chat. True when it was stored."""
    if view is None:
        return False
    try:
        session = context.session
        if not isinstance(session, WebsocketSession) or not session.thread_id:
            return False
        layer = get_data_layer()
        if not isinstance(layer, PlannerDataLayer):
            return False
        step, element = saved_rows(view, run_id, session.thread_id, _now(), config.ui.name)
        await layer.create_step(step)  # also makes sure the thread row exists
        await layer.upsert_props_element(element)
        return True
    except Exception:  # a missing copy in the history must never break the run
        logger.exception("Saving the workspace for the chat history failed")
        return False
