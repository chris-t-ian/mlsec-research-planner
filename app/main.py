"""Chainlit entry point: ``uv run chainlit run app/main.py -w``.

Thin layer: the research planner (:mod:`planner_chat`) is the only flow. No retrieval, agent
or security logic lives here.

Startup fails fast: the module runs the core startup checks (configuration, secrets,
strategies, search index) when Chainlit loads it and exits with a readable message if any
fails. Every incoming message passes the per-session rate limit first.

Chat history is stored in SQLite (schema: ``mlsec_planner.persistence``); it needs a
login, so a password callback checks the demo user from .env.
"""

from __future__ import annotations

import logging
import uuid

import chainlit as cl
from chainlit.data.sql_alchemy import SQLAlchemyDataLayer
from planner_chat import (
    DEVELOPER_KEY,
    SHOW_PANEL_ACTION,
    handle_idea,
    send_settings,
    set_developer_view,
    show_panel,
    welcome,
)
from starters import starters_for

from mlsec_planner.auth import check_demo_credentials
from mlsec_planner.config import ConfigError, get_settings
from mlsec_planner.persistence import init_db, sqlalchemy_url
from mlsec_planner.security.rate_limit import default_rate_limiter
from mlsec_planner.startup import format_problems, run_checks

logger = logging.getLogger("app")

_startup_problems = run_checks("app")
if _startup_problems:
    _msg = format_problems(_startup_problems)
    logger.critical(_msg)
    raise SystemExit(_msg)

GENERIC_ERROR = (
    "Sorry, something went wrong while handling your message. Please try again. "
    "If it keeps happening, mention error id `{error_id}`."
)


def _error_id() -> str:
    return uuid.uuid4().hex[:8]


# --------------------------------------------------------------------------- persistence


@cl.data_layer
def chat_data_layer() -> SQLAlchemyDataLayer:
    path = init_db(get_settings().paths.resolve().chat_db)  # idempotent
    return SQLAlchemyDataLayer(conninfo=sqlalchemy_url(path))


@cl.password_auth_callback
async def password_auth(username: str, password: str) -> cl.User | None:
    try:
        settings = get_settings()
    except ConfigError:
        logger.exception("Login failed: configuration error")
        return None
    if check_demo_credentials(username, password, settings):
        return cl.User(identifier=username, metadata={"role": "demo", "provider": "credentials"})
    logger.info("Rejected login attempt")
    return None


# --------------------------------------------------------------------------- messages


@cl.on_chat_start
async def on_chat_start() -> None:
    await send_settings()  # the "Developer view" switch (off)
    await welcome()


@cl.set_starters
async def set_starters(user: cl.User | None = None) -> list[cl.Starter]:
    """Demo starters, only in replay mode (their ideas are the recorded runs)."""
    try:
        mode = get_settings().llm.replay_mode
    except ConfigError:
        return []
    return [cl.Starter(label=s.label, message=s.message) for s in starters_for(mode)]


@cl.on_settings_update
async def on_settings_update(settings: dict[str, object]) -> None:
    set_developer_view(settings.get(DEVELOPER_KEY))


@cl.action_callback(SHOW_PANEL_ACTION)
async def on_show_panel(action: cl.Action) -> None:
    await show_panel()


@cl.on_message
async def on_message(message: cl.Message) -> None:
    error_id = _error_id()
    try:
        decision = default_rate_limiter().check(cl.context.session.id)
        if not decision.allowed:
            logger.info("Rate limit hit (session %s)", cl.context.session.id)
            await cl.Message(content=decision.message).send()
            return
        await handle_idea(message.content)
    except Exception:
        logger.exception("Unhandled error in on_message [error id %s]", error_id)
        await cl.Message(content=GENERIC_ERROR.format(error_id=error_id)).send()
