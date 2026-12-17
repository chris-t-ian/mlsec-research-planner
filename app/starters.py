"""Demo starters (pure: no chainlit, no plotly).

Exactly two ideas, shown only in replay mode. The messages are Chris-owned and must stay
byte-identical: the recorded demo runs (dev-01, dev-03) are keyed on the idea text. The
starter message reaches core through the normal ``on_message`` path, nothing here changes it.
Labels are short fixed strings; no icons (no external images).
"""

from __future__ import annotations

from typing import NamedTuple


class StarterSpec(NamedTuple):
    label: str
    message: str


DEV_01 = StarterSpec(
    "Membership inference on synthetic tabular data",
    "Does a local likelihood-ratio membership inference attack beat distance-to-closest-record "
    "(DCR) attacks on synthetic tabular data from TVAE trained on Adult?",
)
DEV_03 = StarterSpec(
    "Suffix attack on an SAE safety monitor",
    "Can fluency-constrained adversarial suffixes suppress an SAE feature used as a safety "
    "monitor while keeping the model's output unchanged?",
)


def starters_for(replay_mode: str) -> list[StarterSpec]:
    """The starters of a session: both in replay mode, none otherwise."""
    return [DEV_01, DEV_03] if replay_mode == "replay" else []
