"""Spotlighting for untrusted text (retrieved papers, API responses, LLM output derived from
them) before it reaches a planner LLM.

Same delimiter scheme as generation.prompts (random per-request boundary, fake delimiters
in the text neutralised), so the system prompts can describe one format.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from mlsec_planner.generation.prompts import new_boundary, sanitize_source_text

__all__ = ["new_boundary", "untrusted_block"]

_UNSAFE_ATTR = re.compile(r"[\x00-\x1f\x7f-\x9f\"<>]")
_WS = re.compile(r"\s+")


def _attr(value: object, max_len: int = 200) -> str:
    v = _WS.sub(" ", _UNSAFE_ATTR.sub(" ", str(value))).strip()
    return v[: max_len - 1] + "…" if len(v) > max_len else v


def untrusted_block(boundary: str, attrs: Mapping[str, object | None], text: str) -> str:
    """One delimited block: `<<SRC-<boundary> k="v" ...>>`, the sanitized text, `<<END-...>>`.

    The text keeps its wording (only control characters and fake delimiters are replaced),
    so quotes the judge copies from it still match the stored passage.
    """
    header = " ".join(f'{k}="{_attr(v)}"' for k, v in attrs.items() if v is not None)
    return f"<<SRC-{boundary} {header}>>\n{sanitize_source_text(text).strip()}\n<<END-{boundary}>>"
