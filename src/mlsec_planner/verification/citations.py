"""Citation parsing and source labelling, shared by the verifier and the answer generator.

Pure helpers (they depend only on ``mlsec_planner.models``): number chunks into sources with
author-year labels, validate ``[n]`` / ``[Tn]`` markers in a model answer, build
:class:`Citation` objects and render the text. Moved out of ``generation/answer.py`` so the
verification code no longer depends on the legacy Q&A path.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from itertools import groupby

from pydantic import BaseModel, ConfigDict

from mlsec_planner.models import (
    Chunk,
    Citation,
    CitationError,
    ScoredChunk,
    Source,
    ToolCitation,
    ToolEvidence,
)

logger = logging.getLogger(__name__)

ARXIV_ABS_URL = "https://arxiv.org/abs/{arxiv_id}"


class GenerationError(RuntimeError):
    """Answer generation failed. The message is safe to show to users."""


# --------------------------------------------------------------------------- labels

_NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}


def surname(name: str) -> str:
    """Family name of ``"First Last"`` or ``"Last, First"`` (suffixes like Jr. dropped)."""
    name = " ".join(name.split())
    if "," in name:
        head = name.split(",", 1)[0].strip()
        if head:
            return head
    tokens = [t for t in name.split() if t.lower().strip(".") not in _NAME_SUFFIXES]
    return tokens[-1] if tokens else name


def author_year_label(authors: Sequence[str], year: int | None, fallback: str) -> str:
    """``Shokri 2017``, ``Shokri and Stronati 2017`` or ``Shokri et al. 2017``."""
    names = [surname(a) for a in authors if a.strip()]
    if not names:
        who = fallback
    elif len(names) == 1:
        who = names[0]
    elif len(names) == 2:
        who = f"{names[0]} and {names[1]}"
    else:
        who = f"{names[0]} et al."
    return f"{who} {year if year is not None else 'n.d.'}"


def make_sources(chunks: Sequence[ScoredChunk | Chunk]) -> list[Source]:
    """Number chunks 1..n and give them author-year labels.

    Different papers with the same label get letter suffixes (``Carlini et al. 2021a``/``b``)
    in order of first appearance; chunks of the same paper share one label.
    """
    plain = [c.chunk if isinstance(c, ScoredChunk) else c for c in chunks]
    base: dict[str, str] = {}
    for c in plain:
        base.setdefault(c.arxiv_id, author_year_label(c.authors, c.year, f"arXiv:{c.arxiv_id}"))
    papers_per_label: dict[str, list[str]] = {}
    for arxiv_id, label in base.items():
        papers_per_label.setdefault(label, []).append(arxiv_id)
    final: dict[str, str] = {}
    for label, ids in papers_per_label.items():
        if len(ids) == 1:
            final[ids[0]] = label
            continue
        sep = "-" if label.endswith("n.d.") else ""
        for i, arxiv_id in enumerate(ids):
            final[arxiv_id] = f"{label}{sep}{chr(ord('a') + i % 26)}"
    return [Source(number=i, chunk=c, label=final[c.arxiv_id]) for i, c in enumerate(plain, 1)]


# --------------------------------------------------------------------------- citations

# One bracket group: "[3]" or "[2, 4]" (positive integers without leading zeros, so math
# like "[0, 1]" is not taken for a citation). A run is several adjacent groups: "[2][4]".
_GROUP = r"\[\s*[1-9]\d*(?:\s*,\s*[1-9]\d*)*\s*\]"
_RUN = re.compile(rf"(?P<pre>[ \t]*)(?P<run>{_GROUP}(?:[ \t]*{_GROUP})*)")
_NUM = re.compile(r"\d+")
_WS = re.compile(r"\s+")


_TOOL_MARKER = re.compile(r"(?P<pre>[ \t]*)\[T(?P<n>[1-9]\d*)\]")
# A run of adjacent tool markers, e.g. "[T1][T2]" or "[T1] [T2]" (rendered as one group).
_TOOL_RUN = re.compile(r"(?P<pre>[ \t]*)(?P<run>\[T[1-9]\d*\](?:[ \t]*\[T[1-9]\d*\])*)")
_TOOL_NUM = re.compile(r"\[T(\d+)\]")


class ParsedCitations(BaseModel):
    model_config = ConfigDict(frozen=True)

    raw_text: str
    text: str
    citations: list[Citation]
    errors: list[CitationError]
    tool_citations: list[ToolCitation] = []


def make_excerpt(text: str, max_chars: int) -> str:
    """Whitespace-normalized start of ``text``, cut at a word boundary."""
    flat = _WS.sub(" ", text).strip()
    if len(flat) <= max_chars:
        return flat
    cut = flat[:max_chars].rsplit(" ", 1)[0] or flat[:max_chars]
    return cut.rstrip(" ,;:") + "…"


def _render_run(numbers: Sequence[int], by_number: dict[int, Source]) -> str:
    parts = []
    for label, group in groupby(numbers, key=lambda n: by_number[n].label):
        parts.append(f"{label} " + "".join(f"[{n}]" for n in group))
    return "(" + "; ".join(parts) + ")"


def _parse_tool_markers(
    raw: str, text: str, tools: Sequence[ToolEvidence]
) -> tuple[str, str, list[ToolCitation], list[CitationError]]:
    """Validate ``[Tn]`` markers: keep valid ones in ``raw``, render ``(name [Tn])`` in ``text``.

    Invalid markers are removed from both and reported once.
    """
    by_number = {t.number: t for t in tools}
    errors: list[CitationError] = []
    cited: list[int] = []

    def _raw(m: re.Match[str]) -> str:
        n = int(m["n"])
        if n not in by_number:
            errors.append(
                CitationError(
                    marker=f"[T{n}]",
                    number=n,
                    reason=f"no tool result with this number ({len(tools)} tool results)",
                )
            )
            logger.warning("Citation error: marker [T%d] refers to no tool result", n)
            return ""
        if n not in cited:
            cited.append(n)
        return m.group(0)

    def _text(m: re.Match[str]) -> str:
        numbers: list[int] = []
        for n in (int(x) for x in _TOOL_NUM.findall(m["run"])):
            if n in by_number and n not in numbers:
                numbers.append(n)
        if not numbers:
            return ""
        pre = m["pre"]
        if not pre and m.start() > 0 and not m.string[m.start() - 1].isspace():
            pre = " "
        parts = [
            f"{name} " + "".join(f"[T{n}]" for n in group)
            for name, group in groupby(numbers, key=lambda n: by_number[n].name)
        ]
        return pre + "(" + "; ".join(parts) + ")"

    new_raw = _TOOL_MARKER.sub(_raw, raw)
    new_text = _TOOL_RUN.sub(_text, text)
    citations = [
        ToolCitation(number=n, name=by_number[n].name, ok=by_number[n].result.ok) for n in cited
    ]
    return new_raw, new_text, citations, errors


def parse_citations(
    text: str,
    sources: Sequence[Source],
    excerpt_chars: int = 300,
    tools: Sequence[ToolEvidence] = (),
) -> ParsedCitations:
    """Validate ``[n]`` and ``[Tn]`` markers in model output and turn them into citations.

    Markers whose number matches no source (or tool result) are removed (with the whitespace
    before them) and reported as :class:`CitationError`. Citations are ordered by first use.
    """
    by_number = {s.number: s for s in sources}
    errors: list[CitationError] = []
    cited: list[int] = []
    raw_parts: list[str] = []
    out_parts: list[str] = []
    pos = 0
    for m in _RUN.finditer(text):
        raw_parts.append(text[pos : m.start()])
        out_parts.append(text[pos : m.start()])
        pos = m.end()
        numbers: list[int] = []
        for n in (int(x) for x in _NUM.findall(m.group("run"))):
            if n not in by_number:
                errors.append(
                    CitationError(
                        marker=f"[{n}]",
                        number=n,
                        reason=f"no source with this number ({len(sources)} sources)",
                    )
                )
                logger.warning(
                    "Citation error: marker [%d] refers to no source (%d sources)",
                    n,
                    len(sources),
                )
            elif n not in numbers:
                numbers.append(n)
        if not numbers:
            continue
        for n in numbers:
            if n not in cited:
                cited.append(n)
        pre = m.group("pre")
        raw_parts.append(pre + "".join(f"[{n}]" for n in numbers))
        if not pre and m.start() > 0 and not text[m.start() - 1].isspace():
            pre = " "
        out_parts.append(pre + _render_run(numbers, by_number))
    raw_parts.append(text[pos:])
    out_parts.append(text[pos:])

    citations = []
    for n in cited:
        s = by_number[n]
        c = s.chunk
        citations.append(
            Citation(
                number=n,
                chunk_id=c.id,
                arxiv_id=c.arxiv_id,
                label=s.label,
                title=c.title,
                section=c.section,
                excerpt=make_excerpt(c.text, excerpt_chars),
                url=ARXIV_ABS_URL.format(arxiv_id=c.arxiv_id),
            )
        )
    raw_text, out_text, tool_citations, tool_errors = _parse_tool_markers(
        "".join(raw_parts), "".join(out_parts), tools
    )
    return ParsedCitations(
        raw_text=raw_text.strip(),
        text=out_text.strip(),
        citations=citations,
        errors=errors + tool_errors,
        tool_citations=tool_citations,
    )


__all__ = [
    "ARXIV_ABS_URL",
    "GenerationError",
    "ParsedCitations",
    "author_year_label",
    "make_excerpt",
    "make_sources",
    "parse_citations",
    "surname",
]
