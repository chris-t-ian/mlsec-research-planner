"""Author-year citation labels for display (pure: no chainlit, no plotly, no LLM).

The verdict names its closest work by paper id ("arxiv:2508.21146"). The typed ``PaperRef``
objects of the graph state carry authors and year, so the UI shows "Ward et al. 2025" instead.
Labels are display text only: nothing here reaches the core or an LLM request.

- one author "Ward 2025", two "Ward and Lee 2025", three or more "Ward et al. 2025";
- no year: "n.d."; no usable author: the title shortened to 60 characters (ellipsis);
- an id without a PaperRef keeps the plain id;
- two papers with the same label get "a", "b" in the order of the paper list.

Author names come from a source (untrusted): the family name is the last token of the first
author string (or the part before a comma), cleaned of LaTeX, control characters and
everything but letters, marks, hyphen, apostrophe and dot. The result still goes through
``escape_md`` (chat) or ``panel_text`` (panel) where it is shown.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping

from display_text import latex_plain

from mlsec_planner.contracts import PaperRef

MAX_TITLE = 60
MAX_FAMILY = 40
MAX_LOCATION = 40
MAX_PAPERS = 500

_KEEP = re.compile(r"[^\w'.\-]", re.UNICODE)


def _clean(text: str) -> str:
    plain = latex_plain(text[:400], 400)
    kept = "".join(
        ch for ch in plain if unicodedata.category(ch) not in ("Cc", "Cf", "Cs", "Co", "Cn")
    )
    return " ".join(kept.split())


def family_name(author: str) -> str:
    """Family name of one author string ("Alice Ward", "Ward, Alice", "A. B. de Ward"); "" when
    nothing usable is left."""
    text = _clean(author)
    if "," in text:
        text = text.split(",", 1)[0]
    parts = text.split()
    if not parts:
        return ""
    name = _KEEP.sub("", parts[-1]).strip(".-'")
    return name[:MAX_FAMILY]


def _short_title(title: str) -> str:
    text = _clean(title)
    if len(text) > MAX_TITLE:
        return text[: MAX_TITLE - 1].rstrip() + "…"
    return text


def citation_label(ref: PaperRef) -> str:
    """The label of one paper (without disambiguation letter)."""
    year = str(ref.year) if ref.year is not None else "n.d."
    count = len(ref.authors)
    first = family_name(ref.authors[0]) if count else ""
    if not first:
        return _short_title(ref.title) or ref.paper_id
    if count == 1:
        return f"{first} {year}"
    second = family_name(ref.authors[1])
    if count == 2 and second:
        return f"{first} and {second} {year}"
    return f"{first} et al. {year}"


class Citations:
    """Immutable id -> label map for one set of papers, plus the id replacement in texts."""

    def __init__(
        self,
        labels: Mapping[str, str] | None = None,
        refs: Mapping[str, PaperRef] | None = None,
    ) -> None:
        self._labels: dict[str, str] = dict(labels or {})
        self._refs: dict[str, PaperRef] = dict(refs or {})
        by_length = sorted(self._labels, key=len, reverse=True)
        ids = "|".join(re.escape(i) for i in by_length)
        tail = r"(?![\w-]|[.:/]\w)"
        # an id already in parentheses collapses into one pair: "(arxiv:..)" -> "(Label)"
        self._pattern = (
            re.compile(rf"\((?P<a>{ids}){tail}\)|(?<![\w:./-])(?P<b>{ids}){tail}") if ids else None
        )

    @classmethod
    def from_papers(
        cls, papers: Iterable[PaperRef], shown: Iterable[str] | None = None
    ) -> Citations:
        """Labels for ``papers`` (first occurrence of an id wins; at most ``MAX_PAPERS``).
        The "a", "b" suffix of equal labels is assigned only among the papers in ``shown``
        (paper ids; None: all), so a lone Ward paper in the display is "Ward et al. 2025"."""
        refs: dict[str, PaperRef] = {}
        for ref in papers:
            if len(refs) >= MAX_PAPERS:
                break
            refs.setdefault(ref.paper_id, ref)
        scope = None if shown is None else set(shown)
        base = {pid: citation_label(ref) for pid, ref in refs.items()}
        counts: dict[str, int] = {}
        for pid, label in base.items():
            if scope is None or pid in scope:
                counts[label] = counts.get(label, 0) + 1
        seen: dict[str, int] = {}
        labels: dict[str, str] = {}
        for pid, ref in refs.items():
            label = base[pid]
            if counts.get(label, 0) > 1 and (scope is None or pid in scope):
                n = seen.get(label, 0)
                seen[label] = n + 1
                label = f"{label}{_letter(n)}"
            labels[pid] = label
            for alt in ref.alt_ids:
                labels.setdefault(alt, label)
        return cls(labels, refs)

    def referenced(self, texts: Iterable[str]) -> set[str]:
        """The paper ids (primary ids) that occur as whole tokens in ``texts``."""
        if self._pattern is None:
            return set()
        alt_to_id = {alt: pid for pid, ref in self._refs.items() for alt in ref.alt_ids}
        found: set[str] = set()
        for text in texts:
            for m in self._pattern.finditer(text):
                token = m.group("a") or m.group("b")
                found.add(alt_to_id.get(token, token))
        return found

    def scoped(self, shown: Iterable[str], texts: Iterable[str] = ()) -> Citations:
        """The same papers with suffixes assigned only among the displayed ones: the ``shown``
        paper ids plus every paper whose id occurs in ``texts`` (displayed prose). A paper that
        is only mentioned in prose therefore never shares a label with a shown paper."""
        return Citations.from_papers(self._refs.values(), set(shown) | self.referenced(list(texts)))

    def anchor(self, passage_id: str) -> str:
        """The source anchor of a quote, "Label, location" (location = the part after "#",
        cleaned and capped); just the label without a location; the plain passage id when the
        paper is unknown."""
        pid, _, loc = passage_id.partition("#")
        if not self.known(pid):
            return passage_id
        location = _clean(loc)[:MAX_LOCATION]
        return f"{self.label(pid)}, {location}" if location else self.label(pid)

    def __bool__(self) -> bool:
        return bool(self._labels)

    def label(self, paper_id: str) -> str:
        """The label of a paper id; the plain id when the paper is unknown."""
        return self._labels.get(paper_id, paper_id)

    def known(self, paper_id: str) -> bool:
        return paper_id in self._labels

    def apply(self, text: str) -> str:
        """``text`` with every whole-token paper id (and alt id) replaced by "(Label)"."""
        if self._pattern is None or not isinstance(text, str):
            return text
        return self._pattern.sub(lambda m: f"({self._labels[m.group('a') or m.group('b')]})", text)


def _letter(n: int) -> str:
    out = ""
    n += 1
    while n > 0 and len(out) < 4:
        n, r = divmod(n - 1, 26)
        out = chr(ord("a") + r) + out
    return out


NO_CITATIONS = Citations()


class CitationStore:
    """The citations of the current gate of one run (set from the graph state, read by the gate
    views). A plain holder object created per run, not a global."""

    def __init__(self) -> None:
        self.current: Citations = NO_CITATIONS

    def set_papers(self, papers: Iterable[PaperRef]) -> None:
        self.current = Citations.from_papers(papers)

    def for_display(self, paper_ids: Iterable[str], texts: Iterable[str] = ()) -> Citations:
        """The current citations with suffixes only among the papers a gate shows or names."""
        return self.current.scoped(paper_ids, texts)
