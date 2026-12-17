"""LaTeX cleanup for DISPLAY (pure: no chainlit, no plotly, no LLM).

Quotes, overlap, difference, the restated idea, the hypothesis and the design text of a paper
or an LLM often hold LaTeX residue (``\\emph{x}``, ``$\\alpha^{2}$``). ``latex_segments`` turns
such text into styled plain-text segments:

- ``\\emph{x}``, ``\\textit{x}`` -> italic segment; ``\\textbf{x}`` -> bold segment (the caller
  renders them: React elements in the panel, ``*x*`` / ``**x**`` added by code in the chat);
- ``\\cite{..}``, ``\\ref{..}``, ``\\label{..}`` (also with ``[..]``), ``\\begin{..}`` and
  ``\\end{..}`` are removed; ``~`` is a space; ``\\%`` ``\\&`` ``\\_`` ``\\#`` ``\\$``
  ``\\{`` ``\\}`` are the literal character;
- simple math in ``$..$``, ``$$..$$``, ``\\(..\\)``, ``\\[..\\]``: common commands become Unicode,
  ``^{x}`` / ``_{x}`` become Unicode super/subscripts when every character has one and
  ``^x`` / ``^(xy)`` otherwise, the delimiters are dropped;
- every other command is dropped and its argument text kept.

The output never holds a backslash. The scan is bounded: the input is cut at ``MAX_INPUT``
characters, every loop advances at least one character, window searches are capped, nesting
depth is capped. It never raises. It changes only the text it is given: quote verification
works on the raw text elsewhere.
"""

# ruff: noqa: RUF001 (the Unicode math symbols are the point of this module)
from __future__ import annotations

import re
from collections.abc import Sequence

MAX_INPUT = 50_000
MATH_WINDOW = 1_000
GROUP_WINDOW = 300
MAX_FAILED_LOOKUPS = 100  # unclosed $ / { lookups per text; then they are literal text
OPT_WINDOW = 200
MAX_DEPTH = 6

Segment = tuple[str, str]  # (style, text); style is "" (plain), "i" (italic) or "b" (bold)

_NAME = re.compile(r"[A-Za-z]+\*?")
_EMPH = frozenset({"emph", "textit", "textsl"})
_BOLD = frozenset({"textbf"})
_DROP_WITH_ARG = frozenset(
    {"cite", "citep", "citet", "citeauthor", "citeyear", "ref", "eqref", "autoref", "cref",
     "label", "begin", "end"}
)  # fmt: skip
_SILENT = frozenset(
    {"item", "noindent", "centering", "bfseries", "itshape", "normalsize", "small", "large",
     "footnotesize", "maketitle", "newpage", "clearpage", "hfill", "vfill"}
)  # fmt: skip
_SPACE_COMMANDS = frozenset({"par", "newline", "linebreak", "quad", "qquad", "hspace", "vspace"})
_LITERAL = {"%": "%", "&": "&", "_": "_", "#": "#", "$": "$", "{": "{", "}": "}"}
_ACCENTS = "'`\"^~=."

GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε",
    "varepsilon": "ε", "zeta": "ζ", "eta": "η", "theta": "θ", "vartheta": "ϑ", "iota": "ι",
    "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "rho": "ρ",
    "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "varphi": "φ", "chi": "χ",
    "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
    "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}  # fmt: skip
SYMBOLS = {
    **GREEK,
    "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "ne": "≠", "neq": "≠", "approx": "≈",
    "sim": "∼", "equiv": "≡", "propto": "∝", "ll": "≪", "gg": "≫", "times": "×",
    "cdot": "·", "pm": "±", "mp": "∓", "infty": "∞", "in": "∈", "notin": "∉", "sum": "∑",
    "prod": "∏", "int": "∫", "to": "→", "rightarrow": "→", "leftarrow": "←",
    "leftrightarrow": "↔", "Rightarrow": "⇒", "Leftarrow": "⇐", "subset": "⊂",
    "subseteq": "⊆", "cup": "∪", "cap": "∩", "partial": "∂", "nabla": "∇", "ldots": "…",
    "cdots": "…", "dots": "…", "forall": "∀", "exists": "∃", "land": "∧", "lor": "∨",
    "neg": "¬", "circ": "∘", "oplus": "⊕", "otimes": "⊗", "ell": "ℓ", "langle": "⟨",
    "rangle": "⟩", "mid": "|", "star": "⋆", "dagger": "†",
}  # fmt: skip
FUNCTIONS = frozenset(
    {"log", "ln", "exp", "sin", "cos", "tan", "min", "max", "sup", "inf", "lim", "arg",
     "det", "Pr", "argmax", "argmin"}
)  # fmt: skip
_MATH_PUNCT = {",": "", ";": "", ":": "", "!": "", " ": " ", "\\": " ", "|": "‖", "-": ""}

_SUP = dict(zip("0123456789+-=()ni", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ", strict=True))
_SUB = dict(zip("0123456789+-=()aehiklmnoprstux", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢₖₗₘₙₒₚᵣₛₜᵤₓ", strict=True))


# --------------------------------------------------------------------------- helpers


def _group_end(s: str, i: int, window: int | None = None) -> int:
    """``s[i]`` is ``{``: the index just after its matching ``}``. Unbalanced: len(s), or -1
    when a ``window`` is given and no match lies within it. One linear scan (at most
    ``window`` characters); ``\\{`` and ``\\}`` do not count."""
    depth = 0
    n = len(s) if window is None else min(len(s), i + window)
    j = i
    while j < n:
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return len(s) if window is None else -1


def _skip_spaces(s: str, i: int) -> int:
    n = len(s)
    while i < n and s[i] in " \t\r\n":
        i += 1
    return i


def _script(arg: str, table: dict[str, str], mark: str) -> str:
    if arg and all(ch in table for ch in arg):
        return "".join(table[ch] for ch in arg)
    if not arg:
        return ""
    return f"{mark}{arg}" if len(arg) == 1 else f"{mark}({arg})"


def _math_arg(s: str, i: int, depth: int) -> tuple[str, int]:
    """One argument after ``^``, ``_``, ``\\frac`` or ``\\sqrt``: (text, next index)."""
    i = _skip_spaces(s, i)
    n = len(s)
    if i >= n:
        return "", n
    if s[i] == "{":
        end = _group_end(s, i)
        inner = s[i + 1 : end - 1] if end > i + 1 and s[end - 1] == "}" else s[i + 1 : end]
        return _math(inner, depth + 1), end
    if s[i] == "\\":
        m = _NAME.match(s, i + 1)
        end = m.end() if m else min(i + 2, n)
        return _math(s[i:end], depth + 1), end
    return _math(s[i], depth + 1), i + 1


def _math(s: str, depth: int = 0) -> str:
    """Math content to plain Unicode text (no backslash in the result)."""
    if depth > MAX_DEPTH:
        return re.sub(r"\\[A-Za-z]*|[{}^_]", "", s)
    out: list[str] = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c == "\\":
            m = _NAME.match(s, i + 1)
            if m is None:
                nxt = s[i + 1] if i + 1 < n else ""
                out.append(_LITERAL.get(nxt) or _MATH_PUNCT.get(nxt, ""))
                i += 2
                continue
            name = m.group(0).rstrip("*")
            i = m.end()
            if name in SYMBOLS:
                out.append(SYMBOLS[name])
            elif name in FUNCTIONS:
                out.append(name)
            elif name == "frac":
                a, i = _math_arg(s, i, depth)
                b, i = _math_arg(s, i, depth)
                out.append(f"{_paren(a)}/{_paren(b)}")
            elif name == "sqrt":
                a, i = _math_arg(s, i, depth)
                out.append("√" + _paren(a))
            # any other command: dropped, an argument group is kept as text (braces dropped)
        elif c in "^_":
            arg, i = _math_arg(s, i + 1, depth)
            out.append(_script(arg, _SUP if c == "^" else _SUB, c))
        elif c in "{}&":
            i += 1
        elif c == "~":
            out.append(" ")
            i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _paren(text: str) -> str:
    return text if len(text) <= 1 else f"({text})"


def _math_close(s: str, i: int, closer: str) -> int:
    """Index of the closer of math that starts at ``i`` (after the opener), or -1. For a single
    ``$`` the pandoc rule: the closer is not preceded by a space and not followed by a digit,
    so "costs $5 and $10" stays text."""
    limit = min(len(s), i + MATH_WINDOW)
    j = i
    while j < limit:
        j = s.find(closer, j, limit + len(closer))
        if j < 0:
            return -1
        if s[j - 1] == "\\" and closer == "$":
            j += 1
            continue
        if closer != "$":
            return j
        after = s[j + 1] if j + 1 < len(s) else ""
        if j > i and not s[j - 1].isspace() and not after.isdigit():
            return j
        j += 1
    return -1


# --------------------------------------------------------------------------- scanner


class _Out:
    def __init__(self) -> None:
        self.segs: list[list[str]] = []  # [style, text]

    def add(self, style: str, text: str) -> None:
        if not text:
            return
        if self.segs and self.segs[-1][0] == style:
            self.segs[-1][1] += text
        else:
            self.segs.append([style, text])

    def last_char(self) -> str:
        return self.segs[-1][1][-1] if self.segs else ""

    def drop_trailing_space(self) -> None:
        if self.segs and self.segs[-1][1].endswith(" "):
            self.segs[-1][1] = self.segs[-1][1][:-1]


class _Scanner:
    """One pass over the text: current style, the stack of open braces, the output."""

    def __init__(self, s: str) -> None:
        self.s = s
        self.out = _Out()
        self.style = ""
        self.stack: list[str | None] = []  # per open "{": the style to restore, or None (group)
        self.failed = 0  # failed lookups for a closer; bounded, so the scan stays linear

    def fail(self) -> None:
        self.failed += 1

    @property
    def lookups_left(self) -> bool:
        return self.failed < MAX_FAILED_LOOKUPS

    def run(self) -> list[list[str]]:
        s, n, out = self.s, len(self.s), self.out
        i = 0
        while i < n:
            c = s[i]
            if c == "\\":
                i = self.command(i)
            elif c == "$":
                double = s.startswith("$$", i)
                opener = 2 if double else 1
                end = -1
                if self.lookups_left:
                    end = _math_close(s, i + opener, "$$" if double else "$")
                    if end < 0:
                        self.fail()
                if end >= 0:
                    out.add(self.style, _math(s[i + opener : end]))
                    i = end + opener
                else:
                    out.add(self.style, "$")
                    i += 1
            elif c == "{":
                self.stack.append(None)
                i += 1
            elif c == "}":
                if self.stack:
                    prev = self.stack.pop()
                    if prev is not None:
                        self.style = prev
                i += 1
            elif c == "\n" or (c == "\r" and not s.startswith("\r\n", i)):
                out.add(self.style, "\n")  # paragraph breaks survive; the callers decide
                i += 1
            elif c in "~\r\t":
                out.add(self.style, " ")
                i += 1
            else:
                out.add(self.style, c)
                i += 1
        return out.segs

    def command(self, i: int) -> int:
        """Handle the command at ``s[i] == "\\"``; returns the next index (always > i)."""
        s, n, out, style = self.s, len(self.s), self.out, self.style
        if i + 1 >= n:
            return n  # a trailing backslash
        nxt = s[i + 1]
        m = _NAME.match(s, i + 1)
        if m is None:
            if nxt in "([":
                closer = "\\)" if nxt == "(" else "\\]"
                end = -1
                if self.lookups_left:
                    end = _math_close(s, i + 2, closer)
                    if end < 0:
                        self.fail()
                if end >= 0:
                    out.add(style, _math(s[i + 2 : end]))
                    return end + 2
            elif nxt in _LITERAL:
                out.add(style, _LITERAL[nxt])
            elif nxt in "\\ ":
                out.add(style, " ")
            # accents (\"o), \, \; \! \- and the rest: the character after is kept as text
            return i + 2
        name = m.group(0).rstrip("*")
        j = m.end()
        if name in _EMPH or name in _BOLD:
            k = _skip_spaces(s, j)
            if k < n and s[k] == "{":
                self.stack.append(style)
                self.style = "i" if name in _EMPH else "b"
                return k + 1
            return j
        if name in _DROP_WITH_ARG:
            k = _skip_spaces(s, j)
            if k < n and s[k] == "[":
                close = s.find("]", k, min(n, k + OPT_WINDOW))
                if close >= 0:
                    k = _skip_spaces(s, close + 1)
            if k < n and s[k] == "{":
                end = _group_end(s, k, GROUP_WINDOW) if self.lookups_left else -1
                if end < 0:
                    self.fail()  # unclosed: keep the text, drop only the command token
                    return j
                j = end
            if out.last_char() == " " and j < n:
                if s[j] in ".,;:)":
                    out.drop_trailing_space()
                elif s[j] in " \t\r\n":
                    j = _skip_spaces(s, j)  # no double blank where a citation was removed
            return j
        if name in SYMBOLS:
            out.add(style, SYMBOLS[name])
            return j
        if name in FUNCTIONS:
            out.add(style, name)
            return j
        if name in _SPACE_COMMANDS:
            out.add(style, " ")
        elif name not in _SILENT and not (j < n and s[j] in "{["):
            out.add(style, name)  # not a command with an argument ("C:\\Users"): keep the word
            return j
        return _skip_spaces(s, j)  # TeX eats the spaces after a command


def latex_segments(text: str, limit: int | None = None) -> tuple[Segment, ...]:
    """Styled plain-text segments of ``text`` (see the module docstring). Never raises, never
    returns a backslash. With ``limit`` the total length is capped (an ellipsis is appended)."""
    if not isinstance(text, str) or not text:
        return ()
    cut = len(text) > MAX_INPUT
    try:
        raw = _Scanner(text[:MAX_INPUT]).run()
    except Exception:  # never a crash for display text: fall back to the text without commands
        raw = [["", re.sub(r"\\[A-Za-z]*|[{}$]", "", text[:MAX_INPUT])]]
    segs: list[Segment] = []
    for style, t in raw:
        t = t.replace("\\", "")
        if not t:
            continue
        if not t.strip():
            style = ""  # emphasis of nothing but blanks is just a blank
        if segs and segs[-1][0] == style:
            segs[-1] = (style, segs[-1][1] + t)
        else:
            segs.append((style, t))
    if cut:
        segs.append(("", "…"))
    return cap_segments(tuple(segs), limit) if limit is not None else tuple(segs)


def cap_segments(segs: Sequence[Segment], limit: int) -> tuple[Segment, ...]:
    """The segments cut to ``limit`` characters in total, with an ellipsis when cut."""
    if limit <= 0:
        return ()
    total = sum(len(t) for _, t in segs)
    if total <= limit:
        return tuple(segs)
    out: list[Segment] = []
    left = limit - 1
    for style, t in segs:
        if left <= 0:
            break
        out.append((style, t[:left]))
        left -= len(t)
    if out:
        style, t = out[-1]
        out[-1] = (style, t.rstrip() + "…")
    return tuple(out)


def latex_plain(text: str, limit: int | None = None) -> str:
    """The cleaned text without any styling."""
    plain = "".join(t for _, t in latex_segments(text, limit))
    return re.sub(r"[ ]*\n\s*", " ", plain)  # line and paragraph breaks are one blank
