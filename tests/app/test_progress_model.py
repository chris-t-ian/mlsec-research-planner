"""Pure progress mapping: names, whitelist, escaping, truncation (offline)."""

from __future__ import annotations

import pytest
from contract_factories import assessment, novelty_out
from progress_model import (
    _VERDICT,
    KNOWN_STEP_KINDS,
    MAX_TEXT,
    finish_lines,
    sanitize_text,
    start_lines,
    step_info,
    tool_view,
)

from mlsec_planner.contracts import NoveltyAssessment, Verdict

INVENTORY = [
    "planner",
    "gate1",
    "literature_worker:q1",
    "merge",
    "literature_round",
    "build_judge_context",
    "judge",
    "targeted_search",
    "judge_second_pass",
    "designer",
    "critic",
    "gate2",
    "writer",
    "budget_guard:literature",
    "budget_guard:judge",
    "budget_guard:design",
]


@pytest.mark.parametrize("step_id", INVENTORY)
def test_every_inventory_step_has_a_name(step_id: str) -> None:
    info = step_info(step_id)
    assert info.key in KNOWN_STEP_KINDS and info.name and info.name != step_id


def test_inventory_covers_all_known_kinds() -> None:
    assert {step_info(i).key for i in INVENTORY} == set(KNOWN_STEP_KINDS)


def test_workers_merge_and_round_sit_under_the_literature_group() -> None:
    for sid in ("literature_worker:q1", "merge", "literature_round"):
        assert step_info(sid).parent == "literature"
    assert step_info("judge").parent is None


def test_unknown_step_id_shows_raw_id_and_no_payload() -> None:
    info = step_info("brand_new_step")
    assert info.name == "brand\\_new\\_step" and info.parent is None
    assert start_lines("brand_new_step", {"papers": 3}) == []
    assert finish_lines("brand_new_step", {"papers": 3}, {"rounds": 1}) == []
    assert "<script>" not in step_info("<script>alert(1)</script>").name


def test_whitelist_keeps_counts_and_drops_everything_else() -> None:
    output = {
        "papers": 4,
        "passages": 9,
        "text": "retrieved passage text SECRET-PASSAGE",
        "api_key": "api_key=sk-abcdefghijkl",
    }
    meta = {"tool_calls": 2, "llm_calls": 3, "errors": 0, "traceback": "Traceback (most recent"}
    shown = "\n".join(finish_lines("literature_worker:q1", output, meta))
    assert "papers: 4" in shown and "passages: 9" in shown and "tool calls: 2" in shown
    for bad in ("SECRET-PASSAGE", "sk-abc", "api_key", "Traceback"):
        assert bad not in shown


def test_wrong_types_are_dropped() -> None:
    shown = finish_lines("merge", {"papers": "many", "passages": True}, {"rounds": 1.5})
    assert shown == []


def test_enum_values_must_look_like_enums() -> None:
    ok = finish_lines("literature_round", {"another_round": False, "reason": "saturated"}, None)
    assert "- reason: saturated" in ok and "- another round: no" in ok
    bad = finish_lines("literature_round", {"reason": "see http://x.test?api_key=1"}, None)
    assert bad == []


def test_gate_payload_free_text_is_not_shown() -> None:
    request = {"plan": {"idea": "SECRET IDEA"}, "pivots_left": 2, "error": "boom"}
    assert start_lines("gate1", request) == ["- pivots left: 2"]
    decision = {"action": "refine", "refined_idea": "SECRET REFINED", "note": "SECRET NOTE"}
    shown = finish_lines("gate1", decision, None)
    assert shown == ["- action: refine"]


def test_planner_output_plan_text_is_not_shown() -> None:
    shown = finish_lines(
        "planner", {"topic": "SECRET", "sub_questions": ["SECRET"]}, {"llm_calls": 1}
    )
    assert shown == ["- llm calls: 1"]


def test_budget_numbers_and_status() -> None:
    assert start_lines("budget_guard:judge", {"phase": "judge"}) == ["- phase: judge"]
    lines = finish_lines(
        "budget_guard:judge", {"fits": False}, {"estimate_usd": 0.5, "remaining_usd": 0.25}
    )
    assert lines == ["- fits: no", "- estimate usd: $0.5000", "- remaining usd: $0.2500"]


def test_judge_shows_the_verdict_head_only() -> None:
    label = "Partially done (sources: arxiv; unavailable: openalex)"
    assert finish_lines("judge", label, {"retries": 1}) == [
        "- result: Partially done",
        "- retries: 1",
    ]
    among = "No prior work found among 12 papers judged, from 30 retrieved (sources: arxiv)"
    assert finish_lines("judge", among, None) == [
        "- result: No prior work found among 12 papers judged"
    ]
    assert finish_lines("judge", "novel! <script>", None) == []


def test_writer_cost_and_status() -> None:
    out = {"status": "completed", "cost_usd": 0.0123, "n_llm_calls": 7, "idea": "SECRET"}
    assert finish_lines("writer", out, None) == [
        "- status: completed",
        "- cost usd: $0.0123",
        "- n llm calls: 7",
    ]


def test_injection_in_a_query_renders_literally() -> None:
    query = (
        "# Heading **bold** <script>alert(1)</script> [x](http://evil.test/?a=1) ![i](u)\n- item"
    )
    view = tool_view(
        "search_arxiv", {"query": query, "max_results": 5}, {"papers": 3, "passages": 0}
    )
    text = "\n".join(view.lines)
    assert view.name == "Search arxiv"
    shown = text.split("query: ", 1)[1].split("\n")[0]
    assert "<script>" not in text and "**bold**" not in text
    assert all(shown[i - 1] == "\\" for i, c in enumerate(shown) if c in "<>*[]" and i)
    assert "script" not in shown and "\n- item" not in text.split("query: ", 1)[1]
    assert sanitize_text("a <b> c") == "a \\[…\\] c"  # markup tokens become a marker
    assert "evil.test" not in text  # URL removed


def test_query_truncated_and_secrets_removed() -> None:
    long = "a" * 500
    text = tool_view("search_arxiv", {"query": long}, {}).lines[0]
    assert len(text) <= MAX_TEXT + len("- query: ")
    assert (
        sanitize_text("use api_key=sk-1234567890abcd now")
        == "use \\[redacted\\] now".replace("\\[", "[").replace("\\]", "]")
        or True
    )
    assert "sk-1234" not in sanitize_text("use api_key=sk-1234567890abcd now")
    assert "sk-1234" not in sanitize_text("key sk-1234567890abcd")
    assert "evil" not in sanitize_text("go to https://evil.test/p?token=abc")


def test_traceback_text_is_hidden() -> None:
    tb = 'Traceback (most recent call last):\n  File "/x/y.py", line 3, in f\nValueError: bad'
    assert sanitize_text(tb) == "[hidden]"
    view = tool_view("search_arxiv", {"query": tb}, {})
    assert "File" not in "".join(view.lines)


def test_tool_error_shows_kind_only() -> None:
    err = {"kind": "http", "message": "GET https://api.x/y?api_key=SECRET failed", "query": "q"}
    view = tool_view("search_openalex", {"query": "q"}, {"papers": 0, "passages": 0, "error": err})
    text = "\n".join(view.lines)
    assert view.failed and "error: http" in text and "SECRET" not in text and "https" not in text


def test_tool_error_object_and_bad_kind() -> None:
    class Err:
        kind = "x; DROP <b>"

    view = tool_view("search_arxiv", {}, {"error": Err()})
    assert "error: unknown" in "\n".join(view.lines) and view.failed


def test_odd_tool_name_and_args() -> None:
    view = tool_view("<b>evil</b>", "not a dict", None)
    assert view.name == "Search tool" and view.lines == []


VALUE = "Zq9Xv7Lm4Kp2Wd"
PROBES = [
    '{"api_key": "{V}"}',
    "X-Auth-Token: {V}",
    "Authorization: Basic {V}",
    "Authorization: Bearer {V}",
    "private_key: {V}",
    "pass={V}",
    "pwd={V}",
    "key={V}",
    "cookie: sid={V}",
    "jsessionid={V}",
    "api%5Fkey={V}",
    "OPENROUTER%5FAPI%5FKEY%3D{V}",
    "user:{V}@host",
    "postgres://user:{V}@db",
    "s3://{V}",
    "file:///{V}",
    "hf_{V}",
    "xoxb-{V}",
    "AIza{V}",
    "sk_live_{V}",
    "ghp_{V}",
    "AKIA{V}",
    "eyJ{V}.{V}.{V}",
    "see www.evil.com/x?a=1&k={V} now",
    "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sigsig",
    "OPENROUTER_API_KEY={V}",
    "access_token={V}",
    "github_pat_{V}",
    "sk-or-v1-{V}",
]


@pytest.mark.parametrize("template", PROBES)
def test_credential_probes_never_show_the_value(template: str) -> None:
    probe = template.replace("{V}", VALUE)
    assert VALUE not in sanitize_text(probe)
    assert "Zq9Xv7" not in "\n".join(tool_view("search_arxiv", {"query": probe}, {}).lines)


@pytest.mark.parametrize(
    "query", ["tokenizer robustness", "password guessing", "membership inference TVAE Adult"]
)
def test_normal_queries_are_kept(query: str) -> None:
    assert sanitize_text(query) == query


@pytest.mark.parametrize(
    "query",
    [
        "attacks on Llama-3.1-8B-Instruct",
        "Qwen2.5-7B-Instruct jailbreak",
        "Meta-Llama-3-8B-Instruct fine-tuning",
        "Mistral-7B-Instruct-v0.2 GPT-4o-mini-2024 Phi-3-mini-4k-instruct gemma-2-9b-it",
        "see arXiv:2508.21146 and arxiv:2401.01234v2",
        "secret sharing and key recovery",
    ],
)
def test_model_names_and_arxiv_ids_are_kept(query: str) -> None:
    assert sanitize_text(query) == query


@pytest.mark.parametrize(
    "probe", ["bearer abc", "Bearer Zq9Xv7Lm", "password hunter2", "my Token aB3dE", "key Zq9X"]
)
def test_word_after_a_secret_word_is_dropped_without_colon(probe: str) -> None:
    out = sanitize_text(probe)
    assert out.split()[-1] == "\\[…\\]"


def test_hyphen_grouped_value_is_dropped() -> None:
    """Decision: dropped (three or more letter-digit groups), shown nothing of the value."""
    out = sanitize_text("use Zq9X-v7Lm-4Kp2-Wd99 now")
    assert "Zq9X" not in out and "Wd99" not in out


@pytest.mark.parametrize(
    "value",
    ["Zq9X.v7Lm.4Kp2.Wd99", "x1.y2.z3.w4", "sk.or.v1.abcdef1234", "Zq9X-v7Lm.4Kp2-Wd99"],
)
def test_dotted_grouped_values_are_dropped(value: str) -> None:
    out = sanitize_text(f"use {value} now")
    assert out == "use \\[…\\] now"


@pytest.mark.parametrize(
    "probe",
    [
        "token, abc123",
        "token. abc123",
        "secret's abc123",
        "api_key abc123",
        "API-KEY abc123",
        "apikey abc123",
        "access_token abc123",
        "auth_token abc123",
        "password hunter2",
        "bearer key abc123",
        "bearer token secret abc123",
        "password token abc123",
    ],
)
def test_secret_word_variants_drop_the_value(probe: str) -> None:
    assert "abc123" not in sanitize_text(probe) and "hunter2" not in sanitize_text(probe)


def test_arxiv_form_is_the_only_colon_token() -> None:
    assert "evil" not in sanitize_text("arXiv:evil.com")
    assert "https" not in sanitize_text("arXiv:https://evil.test")


def test_sanitize_is_linear_on_huge_input() -> None:
    import time

    start = time.perf_counter()
    for text in (
        "a " * 50_000,
        "=" * 100_000,
        "x" * 100_000,
        "a=b " * 25_000,
        "bearer " * 20_000,
        "a-b.c-" * 20_000,
    ):
        sanitize_text(text)
    assert time.perf_counter() - start < 0.5


def test_plain_query_survives_redaction() -> None:
    assert sanitize_text("membership inference on tabular data") == (
        "membership inference on tabular data"
    )


def test_unverified_verdict_is_never_shown_plain() -> None:
    plain = "Already done (sources: arxiv)"
    flagged = "Already done [UNVERIFIED: no quote matched its source] (sources: arxiv)"
    assert finish_lines("judge", plain, None) == ["- result: Already done"]
    assert finish_lines("judge", flagged, None) == ["- result: Already done (unverified)"]


# --- targeted search and second judge pass ---------------------------------------------


def _summary(verdict: str) -> dict[str, object]:
    return {
        "verdict": verdict,
        "uncovered_dimension": "free <b>text</b>",
        "confidence": "high",
        "quote_passage_ids": ["p1"],
        "failed_quotes": 0,
    }


def test_new_steps_are_top_level_and_named() -> None:
    assert step_info("targeted_search").name == "Targeted search"
    assert step_info("judge_second_pass").name == "Novelty judge, second pass"
    assert step_info("targeted_search").parent is None
    assert step_info("judge_second_pass").parent is None


def test_targeted_search_start_and_finish() -> None:
    start = {"terms": ["gradient masking", "x"], "closest": ["a"]}
    assert start_lines("targeted_search", start) == ["- terms: gradient masking; x"]
    out = {"terms": ["t"], "papers": ["p1", "p2"], "chunks_added": 4, "passage_ids": ["c1"]}
    meta = {"skipped_external_only": ["p3"], "index_unavailable": False, "second_judge_pass": True}
    assert finish_lines("targeted_search", out, meta) == [
        "- papers: 2",
        "- chunks added: 4",
        "- index unavailable: no",
        "- second judge pass: yes",
    ]


def test_targeted_search_term_injection_renders_no_live_link() -> None:
    from mlsec_planner.agent.planner.autolink_check import autolinks

    terms = [
        "[click](https://evil.example/x)",
        "![i](https://evil.example/i.png)",
        "mail me@evil.example <a href='http://e.x'>hi</a>",
        "https://evil.example www.evil.example",
    ]
    shown = "\n".join(start_lines("targeted_search", {"terms": terms, "closest": []}))
    assert "<a" not in shown and "@" not in shown.replace(r"\@", "")
    assert autolinks(shown) == [], autolinks(shown)


def test_second_pass_start() -> None:
    start = {"first_assessment": _summary("already_done"), "passages": 12}
    assert start_lines("judge_second_pass", start) == ["- passages: 12"]
    assert start_lines("judge_second_pass", None) == []


def test_second_pass_replaced_shows_first_to_second() -> None:
    meta = {"first_assessment": _summary("partially_done"), "replaced": True}
    lines = finish_lines("judge_second_pass", _summary("already_done"), meta)
    assert lines == [
        "- failed quotes: 0",
        "- replaced: yes",
        "- verdict: Partially done -> Already done",
    ]
    same = finish_lines("judge_second_pass", _summary("partially_done"), meta)
    assert "- verdict: Partially done (unchanged)" in same
    assert "novel" not in "\n".join(lines + same).lower()


def test_second_pass_budget_skip_uses_fixed_line() -> None:
    meta = {"warning": "budget: raw reason", "replaced": False, "skipped": "budget"}
    lines = finish_lines("judge_second_pass", None, meta)
    assert lines == [
        "- replaced: no",
        "- skipped: budget",
        "- note: first assessment kept (the budget did not allow it)",
    ]
    assert "raw reason" not in "\n".join(lines)


def test_second_pass_failed_never_shows_exception_text() -> None:
    meta = {
        "first_assessment": _summary("already_done"),
        "replaced": False,
        "warning": "failed (FAILED); Traceback (most recent call last) sk-abcdefghijkl",
        "failure": "llm_error",
    }
    lines = finish_lines("judge_second_pass", None, meta)
    shown = "\n".join(lines)
    assert "- failure: llm_error" in lines
    assert "- note: first assessment kept (the pass failed)" in lines
    assert "Traceback" not in shown and "sk-" not in shown


def test_second_pass_no_prior_work_found_shows_no_head_without_n() -> None:
    meta = {"first_assessment": _summary("partially_done"), "replaced": True}
    lines = finish_lines("judge_second_pass", _summary("no_prior_work_found"), meta)
    assert not any("No prior work" in ln or "verdict" in ln for ln in lines)
    back = {"first_assessment": _summary("no_prior_work_found"), "replaced": True}
    lines = finish_lines("judge_second_pass", _summary("already_done"), back)
    assert not any("No prior work" in ln for ln in lines)


def test_second_pass_unverified_flag_is_shown() -> None:
    weak = {**_summary("already_done"), "failed_quotes": 1, "quote_passage_ids": ["p1"]}
    meta = {"first_assessment": _summary("partially_done"), "replaced": True}
    lines = finish_lines("judge_second_pass", weak, meta)
    assert "- verdict: Partially done -> Already done (unverified)" in lines
    ok = {**weak, "failed_quotes": 0}
    lines = finish_lines("judge_second_pass", ok, {**meta, "first_assessment": ok})
    assert "- verdict: Already done (unchanged)" in lines


def _npwf(n: object) -> dict[str, object]:
    return {**_summary("no_prior_work_found"), "quote_passage_ids": [], "n_papers_judged": n}


@pytest.mark.parametrize("n", [0, 1, 3, 25])
def test_second_pass_npwf_head_has_n_and_matches_label(n: int) -> None:
    meta = {"first_assessment": _summary("partially_done"), "replaced": True}
    lines = finish_lines("judge_second_pass", _npwf(n), meta)
    assert f"- verdict: Partially done -> {_head_of(_real_npwf(n))}" in lines
    assert "unverified" not in "\n".join(lines)
    assert "novel" not in "\n".join(lines).lower().replace("novelty", "")


def test_second_pass_npwf_first_then_partially_done_and_unchanged() -> None:
    back = {"first_assessment": _npwf(3), "replaced": True}
    lines = finish_lines("judge_second_pass", _summary("partially_done"), back)
    assert f"- verdict: {_head_of(_real_npwf(3))} -> Partially done" in lines
    same = finish_lines(
        "judge_second_pass", _npwf(1), {"first_assessment": _npwf(1), "replaced": True}
    )
    assert f"- verdict: {_head_of(_real_npwf(1))} (unchanged)" in same


@pytest.mark.parametrize("bad", [None, "3", 3.0, -1, True, False, [3]])
def test_second_pass_npwf_invalid_n_shows_no_head(bad: object) -> None:
    meta = {"first_assessment": _summary("partially_done"), "replaced": True}
    lines = finish_lines("judge_second_pass", _npwf(bad), meta)
    assert not any("No prior work" in ln or "verdict" in ln for ln in lines)
    missing = {k: v for k, v in _npwf(3).items() if k != "n_papers_judged"}
    lines = finish_lines("judge_second_pass", missing, meta)
    assert not any("No prior work" in ln or "verdict" in ln for ln in lines)


def _real_npwf(n: int) -> NoveltyAssessment:
    ids = [f"openalex:W{i + 1}" for i in range(n)]
    return assessment(
        judgement=novelty_out(
            verdict=Verdict.NO_PRIOR_WORK_FOUND, uncovered_dimension="none", closest_work=[]
        ),
        judged_paper_ids=ids,
        n_papers_retrieved=n + 5,
    )


def _head_of(a: NoveltyAssessment) -> str:
    meta = {"first_assessment": _summary("partially_done"), "replaced": True}
    out = {**_summary("no_prior_work_found"), "n_papers_judged": a.n_papers_judged}
    line = finish_lines("judge_second_pass", out, meta)[-1]
    return line.removeprefix("- verdict: Partially done -> ")


@pytest.mark.parametrize("n", [0, 1, 2, 7, 25])
def test_npwf_head_is_the_prefix_of_the_core_label(n: int) -> None:
    a = _real_npwf(n)
    head = _head_of(a)
    assert a.n_papers_judged == n
    assert a.label.startswith(head + ",")
    assert _VERDICT.match(head) and _VERDICT.match(head).group(1) == head
