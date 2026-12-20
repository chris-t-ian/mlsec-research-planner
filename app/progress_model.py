"""Pure mapping of core progress events to what the UI shows (no chainlit, no plotly).

Every planner ``step_id`` has a display name and an optional parent group. What is shown
per step is a WHITELIST of typed values (counts, flags, money, enums, a verdict head); any
other key or any value of the wrong type is dropped. Free text from the LLM or from
retrieved sources (idea, sub-questions, plans, passages, error messages) is never shown;
the only exception is a worker search query, which goes through redact, truncate and
``escape_md``. Unknown step ids are shown with the raw id as name and no payload.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from mlsec_planner.agent.planner.report_markdown import escape_md

MAX_TEXT = 200  # characters of a worker query shown (before escaping)
GROUP_LITERATURE = "literature"
GROUP_NAMES = {GROUP_LITERATURE: "Literature search"}

_ENUM = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,59}$")
_ID = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
_VERDICT = re.compile(
    r"^(Already done|Partially done|No prior work found among \d{1,6} papers? judged)\b"
)
_VERDICT_HEADS = {
    "already_done": "Already done",
    "partially_done": "Partially done",
}
MAX_TERMS = 5
MAX_TERM = 60
_UNVERIFIED = "[UNVERIFIED"
_WORD = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.'+-]{0,39}$")
_PREFIXES = (
    "sk-",
    "sk_",
    "or-",
    "ghp_",
    "gho_",
    "ghu_",
    "ghs_",
    "ghr_",
    "github_pat_",
    "hf_",
    "xox",
    "AIza",
    "AKIA",
    "ASIA",
    "eyJ",
    "www.",
)
_ARXIV = re.compile(r"^(?:arXiv|arxiv):\d{4}\.\d{4,5}(?:v\d{1,3})?$")
_SECRET_WORDS = frozenset(
    {
        "password",
        "passwd",
        "token",
        "secret",
        "key",
        "apikey",
        "accesstoken",
        "authtoken",
        "refreshtoken",
        "sessiontoken",
        "accesskey",
        "authkey",
        "secretkey",
        "privatekey",
    }
)
MAX_INPUT = 1000
MARKER = "[…]"
_TRACEBACK = re.compile(r"Traceback \(most recent call last\)|\bFile \"[^\"]+\", line \d+")

# kind per whitelisted key: int, usd, bool, enum, name, verdict
_Spec = Mapping[str, str]


@dataclass(frozen=True)
class StepFields:
    input: _Spec = None  # type: ignore[assignment]
    output: _Spec = None  # type: ignore[assignment]
    meta: _Spec = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        for f in ("input", "output", "meta"):
            if getattr(self, f) is None:
                object.__setattr__(self, f, {})


@dataclass(frozen=True)
class StepInfo:
    key: str  # canonical step kind ("literature_worker"), "" for an unknown id
    name: str
    parent: str | None  # group key or None
    fields: StepFields


_COUNTS = {"papers": "int", "passages": "int"}

_KNOWN: dict[str, tuple[str, str | None, StepFields]] = {
    "planner": (
        "Planner",
        None,
        StepFields(
            input={"pivot": "int"}, meta={"llm_calls": "int", "llm": "bool", "status": "enum"}
        ),
    ),
    "gate1": ("Gate 1", None, StepFields(input={"pivots_left": "int"}, output={"action": "enum"})),
    "literature_worker": (
        "Literature worker",
        GROUP_LITERATURE,
        StepFields(output=_COUNTS, meta={"tool_calls": "int", "llm_calls": "int", "errors": "int"}),
    ),
    "merge": (
        "Merge results",
        GROUP_LITERATURE,
        StepFields(output=_COUNTS, meta={"rounds": "int"}),
    ),
    "literature_round": (
        "Literature round",
        GROUP_LITERATURE,
        StepFields(
            output={"another_round": "bool", "reason": "enum"},
            meta={"rounds": "int", "new_papers_last_round": "int", "max_rounds": "int"},
        ),
    ),
    "build_judge_context": (
        "Judge context",
        None,
        StepFields(
            output=_COUNTS,
            meta={
                "retrieved_papers": "int",
                "passages_reranked": "int",
                "passage_scorer": "name",
                "passage_scorer_failed": "bool",
                "paper_ranking": "enum",
            },
        ),
    ),
    "judge": (
        "Novelty judge",
        None,
        StepFields(
            input=_COUNTS,
            output={"": "verdict"},  # the output is the label string itself
            meta={"retries": "int", "failed_quotes": "int", "status": "enum"},
        ),
    ),
    "targeted_search": (
        "Targeted search",
        None,
        StepFields(
            input={"terms": "words"},
            output={"papers": "count", "chunks_added": "int"},
            meta={"index_unavailable": "bool", "second_judge_pass": "bool"},
        ),
    ),
    "judge_second_pass": (
        "Novelty judge, second pass",
        None,
        StepFields(
            input={"passages": "int"},
            output={"failed_quotes": "int"},
            meta={"replaced": "bool", "skipped": "enum", "failure": "enum"},
        ),
    ),
    "designer": (
        "Experiment designer",
        None,
        StepFields(
            input={"template": "name"},
            output={"template": "name", "has_config": "bool"},
            meta={"revision": "int", "estimate": "bool", "status": "enum"},
        ),
    ),
    "critic": (
        "Critic",
        None,
        StepFields(
            output={"n_findings": "int", "blocked": "bool"},
            meta={"revision": "int", "redesign": "bool"},
        ),
    ),
    "gate2": (
        "Gate 2",
        None,
        StepFields(input={"revisions_left": "int"}, output={"action": "enum"}),
    ),
    "writer": (
        "Writer",
        None,
        StepFields(
            output={"status": "enum", "cost_usd": "usd", "n_llm_calls": "int"},
            meta={"status": "enum"},
        ),
    ),
    "budget_guard": (
        "Budget check",
        None,
        StepFields(
            input={"phase": "enum"},
            output={"fits": "bool"},
            meta={"estimate_usd": "usd", "remaining_usd": "usd"},
        ),
    ),
}

# Every step id the planner graph emits (decision log: step inventory).
KNOWN_STEP_KINDS = frozenset(_KNOWN)


def step_info(step_id: str) -> StepInfo:
    """Display info for ``step_id`` (``kind`` or ``kind:suffix``). Unknown ids: raw id as
    name (escaped, truncated), no payload."""
    kind, _, suffix = str(step_id).partition(":")
    known = _KNOWN.get(kind)
    if known is None:
        return StepInfo("", escape_md(_clip(str(step_id), 60)), None, StepFields())
    name, parent, fields = known
    if suffix and _ID.match(suffix):
        name = f"{name} {suffix}" if kind == "literature_worker" else f"{name} ({suffix})"
    return StepInfo(kind, name, parent, fields)


_AVATAR_BAD = re.compile(r"[^A-Za-z0-9_ .-]")


def avatar_safe(name: str) -> str:
    """A step name that matches Chainlit's avatar route regex ``^[a-zA-Z0-9_ .-]+$``:
    a trailing ``(x)`` becomes `` - x``, a comma becomes `` -``, any other character goes."""
    shown = re.sub(r"\s*\(([^()]*)\)\s*$", r" - \1", str(name)).replace(",", " -")
    shown = re.sub(r" {2,}", " ", _AVATAR_BAD.sub("", shown)).strip()
    return shown or "Step"


def literature_summary(rounds: int, papers: int | None) -> str:
    """Title of the closed literature group: counts only, no free text, avatar-safe."""
    parts = [f"{rounds} round{'s' if rounds != 1 else ''}"]
    if papers is not None:
        parts.append(f"{papers} paper{'s' if papers != 1 else ''}")
    return avatar_safe("Literature search - " + " - ".join(parts))


_ACTIVITY = {
    "planner": "Planning the research",
    "merge": "Merging the literature results",
    "build_judge_context": "Preparing the evidence for the judge",
    "judge": "Judging novelty",
    "targeted_search": "Running a targeted search",
    "judge_second_pass": "Judging novelty, second pass",
    "designer": "Designing the experiment",
    "critic": "Checking the design",
    "writer": "Writing the report",
}
GATE_DECIDED = "Applying your decision"
# shown from the moment an idea is sent until the planner step starts (building the run's
# tools: paper index, embedding model, source clients; ~5 s on the dev Mac, longer on the first run)
PREPARING = "Loading the paper index"


def activity_text(
    step_id: str, *, round_no: int | None = None, max_rounds: int | None = None
) -> str | None:
    """Plain-words status for a step, from the step kind (fixed strings), the round counter
    and the worker suffix (sanitised). None for steps that do not change the status."""
    kind, _, suffix = str(step_id).partition(":")
    if kind == "literature_worker":
        text = "Searching literature"
        if round_no is not None:
            text += f": round {round_no}"
            if max_rounds is not None:
                text += f" of {max_rounds}"
        if suffix and _ID.match(suffix):
            text += f", worker {sanitize_text(suffix, 20)}"
        return text
    if kind in ("gate1", "gate2"):
        return None
    return _ACTIVITY.get(kind)


def _clip(text: str, limit: int = MAX_TEXT) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _mixed(seg: str) -> bool:
    return any(c.isdigit() for c in seg) and any(c.isalpha() for c in seg)


def _segment_credential(seg: str) -> bool:
    return len(seg) >= 24 or (len(seg) >= 12 and _mixed(seg))


def _credential_shaped(tok: str) -> bool:
    """Per segment (split at ``-`` and ``.``) so model names like ``Qwen2.5-7B-Instruct`` pass;
    a grouped value with three or more letter-digit segments (``Zq9X-v7Lm-4Kp2-Wd99``,
    ``x1.y2.z3.w4``) is dropped as a whole. Known prefixes are checked in the dotted form too."""
    dashed = tok.replace(".", "-")
    if len(tok) >= 10 and (tok.startswith(_PREFIXES) or dashed.startswith(_PREFIXES)):
        return True
    if tok.startswith("www."):
        return True
    segs = re.split(r"[-.]", tok)
    if sum(_mixed(g) for g in segs) >= 3:
        return True
    return any(_segment_credential(seg) for seg in segs)


def _secret_kind(tok: str) -> str | None:
    """``bearer`` or ``secret`` when ``tok`` is a secret word (trailing punctuation and
    separators ignored: ``token,``, ``secret's``, ``API-KEY``, ``api_key``), else None.
    A token ending in ``:`` or ``=`` is handled by the ``key:`` rule instead."""
    if tok.endswith((":", "=")):
        return None
    norm = re.sub(r"[-_ ]", "", re.sub(r"(?:'s)?[,.;'\"]*$", "", tok.lower()))
    if norm == "bearer":
        return "bearer"
    return "secret" if norm in _SECRET_WORDS else None


def _secret_value(tok: str, *, always: bool) -> bool:
    """The word after ``bearer`` is always dropped; after the other secret words only when it
    looks like a value (a digit or an interior capital), so ``password guessing`` survives."""
    return always or any(c.isdigit() for c in tok) or any(c.isupper() for c in tok[1:])


def sanitize_text(text: str, limit: int = MAX_TEXT) -> str:
    """Untrusted free text made safe for a Markdown step, by allowlist: only plain words
    are kept (plus the single form ``arXiv:<id>``); every other token (``=:/@%"{}?&\\`` or a
    scheme) and every credential-shaped word becomes one marker, and so do the two words
    after a ``key:`` / ``key=`` token (``Authorization: Basic <value>``) and the value word
    after ``bearer`` (skipping further secret words) / ``password`` / ``token`` / ``secret`` /
    ``key`` and their variants without a colon. Input is capped first; all steps are linear."""
    text = text[:MAX_INPUT]
    if _TRACEBACK.search(text):
        return "[hidden]"
    out: list[str] = []
    skip = 0
    after: str | None = None  # "bearer" / "secret" when the previous word was a secret word
    for tok in text.split():
        prev, after = after, None
        kind = _secret_kind(tok)
        keep = (_WORD.match(tok) and not _credential_shaped(tok)) or _ARXIV.match(tok)
        if not keep:
            skip = 2 if tok.endswith((":", "=")) else 0
            tok = MARKER
        elif skip:
            skip -= 1
            tok = MARKER
        if tok != MARKER and prev is not None:
            if prev == "bearer" and kind is not None:
                kind = "bearer"  # bearer chain: skip secret words, drop the next other word
            elif _secret_value(tok, always=prev == "bearer"):
                tok = MARKER
        if kind is not None:
            after = kind
        if tok == MARKER and out and out[-1] == MARKER:
            continue
        out.append(tok)
    return escape_md(_clip(" ".join(out), limit))


def _value(kind: str, v: Any) -> str | None:
    if kind == "int":
        return str(v) if isinstance(v, int) and not isinstance(v, bool) else None
    if kind == "usd":
        ok = isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)
        return f"${v:.4f}" if ok else None
    if kind == "bool":
        return ("yes" if v else "no") if isinstance(v, bool) else None
    if kind == "enum":
        s = str(getattr(v, "value", v)) if v is not None else ""
        return s if _ENUM.match(s) else None
    if kind == "name":
        return v if isinstance(v, str) and _NAME.match(v) else None
    if kind == "verdict":
        m = _VERDICT.match(v) if isinstance(v, str) else None
        if not m:
            return None
        return m.group(1) + (" (unverified)" if _UNVERIFIED in v else "")
    if kind == "verdict_enum":
        return _VERDICT_HEADS.get(str(getattr(v, "value", v)))
    if kind == "count":  # a list shown as its length
        return str(len(v)) if isinstance(v, list | tuple) else None
    if kind == "words":  # a few short terms of the user's idea: allowlist, clip, escape
        if not isinstance(v, list | tuple):
            return None
        terms = [sanitize_text(t, MAX_TERM) for t in v[:MAX_TERMS] if isinstance(t, str)]
        terms = [t for t in terms if t]
        return "; ".join(terms) if terms else None
    return None


def _lines(spec: _Spec, data: Any) -> list[str]:
    out: list[str] = []
    if not spec:
        return out
    if "" in spec:  # scalar payload
        shown = _value(spec[""], data)
        return [f"- result: {shown}"] if shown is not None else []
    if not isinstance(data, Mapping):
        return out
    for key, kind in spec.items():
        if key in data:
            shown = _value(kind, data[key])
            if shown is not None:
                out.append(f"- {key.replace('_', ' ')}: {shown}")
    return out


def start_lines(step_id: str, input: Any) -> list[str]:
    return _lines(step_info(step_id).fields.input, input)


def finish_lines(step_id: str, output: Any, metadata: Mapping[str, Any] | None) -> list[str]:
    fields = step_info(step_id).fields
    lines = _lines(fields.output, output)
    seen = {ln.split(":")[0] for ln in lines}
    for ln in _lines(fields.meta, metadata or {}):
        if ln.split(":")[0] not in seen:
            lines.append(ln)
    if step_id.partition(":")[0] == "judge_second_pass":
        lines += _second_pass_lines(output, metadata or {})
    return lines


def judge_head(output: Any) -> str | None:
    """The verdict head of a finished judge step (whitelisted form), else None."""
    return _value("verdict", output)


def _verdict_of(summary: Any) -> str | None:
    """Verdict head. No prior work found needs a valid ``n_papers_judged`` (wording as
    ``NoveltyAssessment.label``) and is never "(unverified)", as in ``verified``. Already or
    partially done get the unverified flag when every quote failed."""
    if not isinstance(summary, Mapping):
        return None
    verdict = str(getattr(summary.get("verdict"), "value", summary.get("verdict")))
    if verdict == "no_prior_work_found":
        n = summary.get("n_papers_judged")
        if isinstance(n, int) and not isinstance(n, bool) and 0 <= n <= 999_999:
            return f"No prior work found among {n} paper{'s' if n != 1 else ''} judged"
        return None
    head = _value("verdict_enum", verdict)
    if head is None:
        return None
    quotes, failed = summary.get("quote_passage_ids"), summary.get("failed_quotes")
    if isinstance(quotes, list) and isinstance(failed, int) and failed >= len(quotes):
        head += " (unverified)"
    return head


def _second_pass_lines(output: Any, meta: Mapping[str, Any]) -> list[str]:
    """First -> second verdict when replaced; otherwise a FIXED friendly line (the core's
    warning text is never shown: it may carry a status or failure detail)."""
    if meta.get("replaced") is True:
        first, second = _verdict_of(meta.get("first_assessment")), _verdict_of(output)
        if first and second:
            return [
                f"- verdict: {first} -> {second}"
                if first != second
                else f"- verdict: {first} (unchanged)"
            ]
        return []
    if meta.get("replaced") is False:
        why = (
            "the budget did not allow it" if meta.get("skipped") == "budget" else "the pass failed"
        )
        return [f"- note: first assessment kept ({why})"]
    return []


@dataclass(frozen=True)
class ToolView:
    name: str
    lines: list[str]
    failed: bool


def tool_view(name: str, args: Any, result: Any) -> ToolView:
    """A worker tool call: source, escaped/truncated query, result counts, error kind."""
    shown = name if isinstance(name, str) and _NAME.match(name) else "tool"
    shown = shown.removeprefix("search_")
    lines: list[str] = []
    query = args.get("query") if isinstance(args, Mapping) else None
    if isinstance(query, str) and query:
        lines.append(f"- query: {sanitize_text(query)}")
    failed = False
    if isinstance(result, Mapping):
        lines += _lines({"papers": "int", "passages": "int"}, result)
        err = result.get("error")
        if err:
            failed = True
            kind = err.get("kind") if isinstance(err, Mapping) else getattr(err, "kind", None)
            label = _value("enum", kind)
            lines.append(f"- error: {label or 'unknown'} (the source could not be searched)")
    return ToolView(f"Search {shown}", lines, failed)
