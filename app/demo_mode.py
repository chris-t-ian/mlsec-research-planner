"""Demo-mode wording (pure: no chainlit, no plotly; takes plain values, returns text).

Inputs are the typed settings values ``llm.replay_mode`` and ``sources.demo_mode``. Nothing
here is free LLM text.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from mlsec_planner.llm_replay import STORE_FILE, ReplayStore

BADGE_REPLAY = (
    "Recorded demo run: answers are replayed from a recording, there are no live model calls."
)
BADGE_RECORD = "This run is being recorded for demo mode (live model calls are stored)."
MISMATCH_REPLAY_LIVE_SOURCES = (
    "Warning: replay mode is on but the sources are live (sources.demo_mode is false). "
    "The run may differ from the recording."
)
MISMATCH_RECORD_CACHED_SOURCES = (
    "Warning: record mode is on but the sources serve cached answers only "
    "(sources.demo_mode is true). The recording may be incomplete."
)
REPLAY_MISS_LINE = (
    "This step was not recorded for demo mode, so the run stopped here. "
    "Please choose the recorded path, for example the gate decision that was recorded."
)
WORKER_MISS_LINE = (
    "Part of the literature search was not recorded for demo mode, "
    "so the result rests on fewer sources."
)
STEP_MISS_LINE = "- not recorded for demo mode"


def badge(replay_mode: str) -> str | None:
    return {"replay": BADGE_REPLAY, "record": BADGE_RECORD}.get(replay_mode)


def mismatch_warning(replay_mode: str, sources_demo_mode: bool) -> str | None:
    if replay_mode == "replay" and not sources_demo_mode:
        return MISMATCH_REPLAY_LIVE_SOURCES
    if replay_mode == "record" and sources_demo_mode:
        return MISMATCH_RECORD_CACHED_SOURCES
    return None


def welcome_lines(replay_mode: str, sources_demo_mode: bool) -> list[str]:
    """Badge and mismatch warning for the chat start (empty when replay_mode is off)."""
    lines = [badge(replay_mode), mismatch_warning(replay_mode, sources_demo_mode)]
    return [x for x in lines if x]


class ChatStart(NamedTuple):
    """What the chat start sends: the WELCOME message, an optional notice (badge and mismatch
    warning, one message) and an optional recording problem (its own message)."""

    welcome: bool
    notice: list[str]
    problem: str | None


def chat_start(replay_mode: str, sources_demo_mode: bool, problem: str | None) -> ChatStart:
    """Decision table (replay_mode x recording state -> messages at chat start).

    - off: WELCOME only.
    - record: WELCOME, then badge and mismatch warning.
    - replay, good recording, sources cached: nothing, so the Chainlit welcome screen (logo,
      composer, starters) stays visible; the "Recorded demo run" badge is sent when the run
      starts and sits in the panel.
    - replay with a mismatch or no usable recording: WELCOME, the notice lines and the
      recording problem (starters are useless then).
    """
    lines = welcome_lines(replay_mode, sources_demo_mode)
    if replay_mode != "replay":
        return ChatStart(True, lines, None)
    if not lines[1:] and problem is None:  # badge only: no warning to show
        return ChatStart(False, [], None)
    return ChatStart(True, lines, problem)


def no_recording_message(cache_dir: Path) -> str:
    return (
        f"No demo recording found in {cache_dir}. "
        "Start the app from the checkout that holds the recording, or switch demo mode off."
    )


def recording_problem(replay_mode: str, cache_dir: Path) -> str | None:
    """Friendly message when replay mode has no usable recording, else None. Read-only: never
    creates or writes the store file (ReplayStore.entries only reads an existing file)."""
    if replay_mode != "replay":
        return None
    path = cache_dir / STORE_FILE
    try:
        if path.is_file() and ReplayStore(path).entries():
            return None
    except Exception:  # unreadable or corrupt file counts as no usable recording
        pass
    return no_recording_message(cache_dir)


def step_miss_line(kind: str) -> str:
    """Run-end line for a miss at a step that is not a literature worker (``kind`` is the
    typed step kind from the progress events, e.g. "planner")."""
    name = kind.replace("_", " ")
    return f"The {name} step was not recorded for demo mode, so the run stopped there."
