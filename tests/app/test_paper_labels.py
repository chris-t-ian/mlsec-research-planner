"""Author-year citation labels (offline, pure)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from card_fixtures import mia_request
from card_markdown import card_markdown
from card_model import build_card
from citations import NO_CITATIONS, Citations, CitationStore, citation_label, family_name
from contract_factories import (
    PAPER_A,
    PAPER_B,
    assessment,
    closest_work_data,
    gate1_request,
    judge_context,
    novelty_out,
    paper,
)
from gate1_model import build_gate1_view, gate1_markdown
from hypothesis import given, settings
from hypothesis import strategies as st
from panel_model import panel_text, start_view, with_gate1, with_gate2
from planner_run import drive_graph, papers_in_state
from shown import md_text

from mlsec_planner.agent.planner.report_markdown import escape_md
from mlsec_planner.contracts import Gate1Decision, Gate2Decision, RunStatus


def ref(authors: list[str], year: int | None = 2025, **over: Any) -> Any:
    return paper(PAPER_A, authors=authors, year=year, **over)


@pytest.mark.parametrize(
    ("authors", "year", "expected"),
    [
        (["Alice Ward"], 2025, "Ward 2025"),
        (["Alice Ward", "Bob Lee"], 2025, "Ward and Lee 2025"),
        (["Alice Ward", "Bob Lee", "Cy Fox"], 2025, "Ward et al. 2025"),
        (["Alice Ward", "Bob Lee", "Cy Fox", "Di Roe"], 2021, "Ward et al. 2021"),
        (["Ward, Alice"], 2025, "Ward 2025"),
        (["A. B. de Ward"], 2025, "Ward 2025"),
        (["Alice Ward"], None, "Ward n.d."),
        (["Alice Ward", "Bob Lee"], None, "Ward and Lee n.d."),
        (["Alice Ward", "", "Cy Fox"], 2025, "Ward et al. 2025"),
        (["Alice Ward", "  "], 2025, "Ward et al. 2025"),
        (["Zoë Müller-Ward"], 2024, "Müller-Ward 2024"),
        (["Alice O'Neil"], 2024, "O'Neil 2024"),
    ],
)
def test_label_forms(authors: list[str], year: int | None, expected: str) -> None:
    assert citation_label(ref(authors, year)) == expected


def test_no_author_uses_the_shortened_title() -> None:
    long = "A very long title " * 10
    label = citation_label(ref([], 2025, title=long))
    assert len(label) <= 60 and label.endswith("…") and label.startswith("A very long")
    assert citation_label(ref([], 2025, title="Short title")) == "Short title"
    assert citation_label(ref(["", " "], 2025, title="Short title")) == "Short title"
    # no author and no usable title: the plain id
    assert citation_label(ref([], 2025, title=" ")) == PAPER_A


@pytest.mark.parametrize(
    "author",
    [
        "Alice <script>alert(1)</script>",
        "[click](https://evil.example/a)",
        "![x](https://evil.example/?q=SECRET)",
        "bob@evil.example",
        "www.evil.example/leak",
        "\u202eevil\u200b",
        "x\x00y\x1b[31m",
        "\\emph{Ward} $\\alpha$",
        "<https://evil.example/angle>",
    ],
)
def test_hostile_authors_are_reduced_to_a_plain_name(author: str) -> None:
    name = family_name(author)
    for bad in "\\<>/@[]()$&|\u202e\u200b\x00\x1b":
        assert bad not in name
    label = citation_label(ref([author, "Bob Lee"]))
    assert panel_text(label, 400) == label  # S1: nothing left for panel_text to remove
    assert escape_md(label) == label or "\\" in escape_md(label)  # S1: and escape_md is safe


@given(st.lists(st.text(max_size=60), max_size=5), st.text(max_size=100))
@settings(max_examples=200, deadline=None)
def test_label_property_never_raises_and_is_bounded(authors: list[str], title: str) -> None:
    label = citation_label(ref(authors, 2025, title=title or "t"))
    assert isinstance(label, str) and len(label) < 200
    assert "\\" not in label and "\n" not in label


def test_duplicates_get_letters_in_list_order() -> None:
    a = paper("arxiv:2501.00001", authors=["Alice Ward"], year=2025)
    b = paper("arxiv:2501.00002", authors=["Alice Ward"], year=2025)
    c = paper("arxiv:2501.00003", authors=["Cy Fox"], year=2025)
    cites = Citations.from_papers([a, b, c])
    assert [
        cites.label(p) for p in ("arxiv:2501.00001", "arxiv:2501.00002", "arxiv:2501.00003")
    ] == [
        "Ward 2025a",
        "Ward 2025b",
        "Fox 2025",
    ]


def test_duplicate_ids_first_occurrence_wins_and_alt_ids_share_the_label() -> None:
    a = paper("arxiv:2501.00001", alt_ids=["doi:10.1234/x"], authors=["Alice Ward"], year=2025)
    again = paper("arxiv:2501.00001", authors=["Zed Other"], year=1999)
    cites = Citations.from_papers([a, again])
    assert cites.label("arxiv:2501.00001") == "Ward 2025" == cites.label("doi:10.1234/x")
    assert cites.label("arxiv:nope") == "arxiv:nope"  # unknown: the plain id
    assert not cites.known("arxiv:nope") and cites.known("doi:10.1234/x")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("arxiv:2508.21146 proposes a local test", "(Ward et al. 2025) proposes a local test"),
        ("see arxiv:2508.21146.", "see (Ward et al. 2025)."),
        ("(arxiv:2508.21146)", "(Ward et al. 2025)"),
        ("(see arxiv:2508.21146)", "(see (Ward et al. 2025))"),
        ("(arxiv:2508.21146v2)", "(arxiv:2508.21146v2)"),
        ("arxiv:2508.211460 differs", "arxiv:2508.211460 differs"),
        ("xarxiv:2508.21146", "xarxiv:2508.21146"),
        ("arxiv:2508.21146v2", "arxiv:2508.21146v2"),
        ("arxiv:2508.21146-b", "arxiv:2508.21146-b"),
        ("arxiv:2508.21146.5", "arxiv:2508.21146.5"),
        ("doi:10.1234/x and arxiv:2508.21146", "(Ward et al. 2025) and (Ward et al. 2025)"),
        ("both arxiv:2508.21146, arxiv:2508.21146", "both (Ward et al. 2025), (Ward et al. 2025)"),
        ("no ids here", "no ids here"),
        ("", ""),
    ],
)
def test_replace_ids_whole_token_only(text: str, expected: str) -> None:
    p = paper(
        "arxiv:2508.21146",
        alt_ids=["doi:10.1234/x"],
        authors=["A Ward", "B Lee", "C Fox"],
        year=2025,
    )
    assert Citations.from_papers([p]).apply(text) == expected


def test_replace_ids_without_papers_changes_nothing() -> None:
    assert NO_CITATIONS.apply("arxiv:1 text") == "arxiv:1 text"
    assert NO_CITATIONS.label("arxiv:2501.00001") == "arxiv:2501.00001"
    assert not NO_CITATIONS


@given(st.text(max_size=300))
@settings(max_examples=200, deadline=None)
def test_replace_property(text: str) -> None:
    cites = Citations.from_papers([paper("arxiv:1234.5678", authors=["A Ward"], year=2025)])
    out = cites.apply(text)
    assert isinstance(out, str)
    assert "arxiv:1234.5678" not in out or "arxiv:1234.5678" in text


# --------------------------------------------------------------------------- views


def _cites() -> Citations:
    return Citations.from_papers(
        [
            paper(PAPER_A, authors=["Alice Ward", "Bob Lee", "Cy Fox"], year=2025),
            paper(PAPER_B, authors=["Dee Roe"], year=2024),
        ]
    )


def _assessment() -> Any:
    out = novelty_out(
        closest_work=[
            closest_work_data(
                overlap=f"{PAPER_A} proposes the same attack",
                difference=f"Unlike {PAPER_B}, it targets TVAE.",
            )
        ]
    )
    return assessment(judgement=out)


def test_panel_heading_is_the_label_and_the_id_stays_in_props() -> None:
    gate = build_gate1_view(gate1_request(assessment=_assessment()))
    view = with_gate1(start_view("idea"), gate, _cites())
    ev = view.verdict.evidence[0]  # type: ignore[union-attr]
    assert ev.label == "Ward et al. 2025" and ev.paper_id == PAPER_A
    assert ev.overlap == "(Ward et al. 2025) proposes the same attack"
    assert ev.difference == "Unlike (Roe 2024), it targets TVAE."
    props = view.to_props()
    assert props["verdict"]["evidence"][0]["label"] == "Ward et al. 2025"
    assert props["developer"] is False


def test_panel_without_citations_keeps_the_plain_id() -> None:
    gate = build_gate1_view(gate1_request(assessment=_assessment()))
    ev = with_gate1(start_view("idea"), gate).verdict.evidence[0]  # type: ignore[union-attr]
    assert ev.label == PAPER_A and ev.overlap.startswith(PAPER_A)


def test_gate2_panel_uses_the_labels() -> None:
    req = mia_request(assessment=_assessment())
    card = build_card(req)
    view = with_gate2(start_view("i"), card, req.assessment, False, _cites())
    assert view.verdict.evidence[0].label == "Ward et al. 2025"  # type: ignore[union-attr]


def test_developer_view_flag_reaches_the_props() -> None:
    assert start_view("i", False, True).to_props()["developer"] is True


def test_chat_text_copies_use_labels_and_keep_ids_in_developer_view() -> None:
    gate = build_gate1_view(gate1_request(assessment=_assessment()))
    user = gate1_markdown(gate, developer=False, cite=_cites())
    dev = gate1_markdown(gate, developer=True, cite=_cites())
    assert "**Ward et al. 2025**" in user and f"**{escape_md(PAPER_A)}**" not in user
    assert "(Ward et al. 2025) proposes the same attack" in user
    assert f"**Ward et al. 2025 ({escape_md(PAPER_A)})**" in dev
    assert escape_md(PAPER_A) in gate1_markdown(gate)  # no citations: as before
    card = build_card(mia_request(assessment=_assessment()))
    text = card_markdown(card, developer=False, cite=_cites())
    assert "**Ward et al. 2025**" in text
    assert "(Ward et al. 2025) proposes the same attack" in text


def test_md_text_escapes_the_label_and_the_text() -> None:
    cites = Citations.from_papers([paper("arxiv:2501.00001", authors=["Alice Ward"], year=2025)])
    assert (
        md_text("arxiv:2501.00001 says *x* [a](b)", cites) == "(Ward 2025) says \\*x\\* \\[a\\](b)"
    )


# --------------------------------------------------------------------------- state access


def _interrupt(request: Any, **values: Any) -> dict[str, Any]:
    return {"__interrupt__": [SimpleNamespace(value=request)], **values}


class _Graph:
    def __init__(self, results: list[Any], snapshot: Any = None) -> None:
        self.results, self.snapshot = list(results), snapshot

    def invoke(self, value: Any, config: Any) -> Any:
        return self.results.pop(0)

    def get_state(self, config: Any) -> Any:
        if self.snapshot is None:
            raise RuntimeError("no snapshot")
        return SimpleNamespace(values=self.snapshot)


async def _inline(fn: Any, *args: Any) -> Any:
    return fn(*args)


async def _drive(graph: Any, on_papers: Any) -> Any:
    async def g1(_r: Any) -> Gate1Decision:
        return Gate1Decision(action="continue")

    async def g2(_r: Any) -> Gate2Decision:
        return Gate2Decision(action="approve")

    return await drive_graph(
        graph,
        {"run_id": "r"},  # type: ignore[typeddict-item]
        {},
        ask_gate1=g1,
        ask_gate2=g2,
        offload=_inline,
        on_papers=on_papers,
    )


async def test_drive_graph_reads_the_papers_from_the_interrupt_values() -> None:
    seen: list[list[str]] = []
    ctx = judge_context()
    final = {"status": RunStatus.COMPLETED}
    graph = _Graph(
        [_interrupt(gate1_request()), _interrupt(mia_request(), judge_context=ctx), final]
    )
    assert await _drive(graph, lambda ps: seen.append([p.paper_id for p in ps])) == final
    assert seen == [[], [PAPER_A, PAPER_B]]


async def test_drive_graph_falls_back_to_the_state_snapshot() -> None:
    seen: list[list[str]] = []
    graph = _Graph(
        [_interrupt(mia_request()), {"status": RunStatus.COMPLETED}],
        snapshot={"judge_context": judge_context()},
    )
    await _drive(graph, lambda ps: seen.append([p.paper_id for p in ps]))
    assert seen == [[PAPER_A, PAPER_B]]


async def test_a_failing_papers_callback_never_breaks_the_gate() -> None:
    def boom(_ps: Any) -> None:
        raise RuntimeError("secret detail")

    graph = _Graph([_interrupt(mia_request()), {"status": RunStatus.COMPLETED}])
    assert (await _drive(graph, boom))["status"] == RunStatus.COMPLETED


def test_papers_in_state_reads_judge_context_then_literature() -> None:
    lit = SimpleNamespace(papers=[paper("arxiv:2501.00009", authors=["Z Zed"])])
    got = papers_in_state({"judge_context": judge_context(), "literature": lit})
    assert [p.paper_id for p in got] == [PAPER_A, PAPER_B, "arxiv:2501.00009"]
    assert papers_in_state({}) == [] and papers_in_state(None) == []


def test_store_holds_the_latest_papers() -> None:
    store = CitationStore()
    assert store.current is NO_CITATIONS
    store.set_papers([paper("arxiv:2501.00001", authors=["A Ward"], year=2020)])
    assert store.current.label("arxiv:2501.00001") == "Ward 2020"


# --------------------------------------------------------------------------- handle_idea


async def test_the_gate_closures_use_the_citations_of_the_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """handle_idea: on_papers feeds the store, the gate 2 closure hands the labels to the
    panel and to the text copy (offline, fakes for every Chainlit object)."""
    import planner_chat as chat

    seen: dict[str, Any] = {}

    class Msg:
        def __init__(self, content: str = "", **_k: Any) -> None:
            self.content = content

        async def send(self) -> None: ...

    class Layer:
        def __init__(self) -> None:
            self.views: list[Any] = []

        async def show(self, view: Any, key: str) -> None:
            self.views.append(view)

        async def close(self, key: str) -> None: ...

    layer = Layer()

    class Sink:
        replay_miss_seen = False
        completed = False

        async def suspend(self, before: Any = None) -> None:
            if before is not None:
                await before()

        async def say(self, *_a: Any) -> None: ...
        async def say_verdict(self, *_a: Any) -> None: ...
        async def close_all(self) -> None: ...

    settings = SimpleNamespace(
        llm=SimpleNamespace(replay_mode="off"),
        sources=SimpleNamespace(demo_mode=False),
        limits=SimpleNamespace(max_question_chars=2000),
        security=SimpleNamespace(max_token_chars=200),
    )

    async def show_card(card: Any, developer: bool = False, cite: Any = None) -> None:
        seen["copy_cite"] = cite

    async def ask2(request: Any, on_timeout: Any = None, card: Any = None) -> Any:
        return Gate2Decision(action="stop")

    async def fake_run(_settings: Any, idea: str, **kw: Any) -> Any:
        kw["on_papers"]([paper(PAPER_A, authors=["Alice Ward"], year=2025)])
        await kw["ask_gate2"](mia_request(assessment=_assessment()))
        return {"status": RunStatus.STOPPED_BY_USER}

    monkeypatch.setattr(chat.cl, "Message", Msg)
    monkeypatch.setattr(chat, "get_settings", lambda: settings)
    monkeypatch.setattr(chat, "open_run_store", lambda s: None)
    monkeypatch.setattr(chat, "ChainlitPanel", lambda _id: layer)
    monkeypatch.setattr(chat, "ProgressSink", lambda *_a, **_k: Sink())
    monkeypatch.setattr(chat, "show_card", show_card)
    monkeypatch.setattr(chat, "ask_gate2", ask2)
    monkeypatch.setattr(chat, "run_planner", fake_run)
    monkeypatch.setattr(chat.cl, "run_sync", None, raising=False)
    monkeypatch.setattr(chat, "PANEL_ELEMENT_ID", "x")
    monkeypatch.setattr("panel_render.PANEL_MIN_GAP_S", 0.0)
    await chat.handle_idea("An idea about probes")
    assert seen["copy_cite"].label(PAPER_A) == "Ward 2025"
    gate2_views = [v for v in layer.views if v.verdict is not None]
    assert gate2_views[0].verdict.evidence[0].label == "Ward 2025"


# --------------------------------------------------------------------------- anchors, scope


@pytest.mark.parametrize(
    ("passage", "expected"),
    [
        ("arxiv:2501.00001#abstract", "Ward 2025, abstract"),
        ("arxiv:2501.00001#3", "Ward 2025, 3"),
        ("arxiv:2501.00001", "Ward 2025"),  # no '#': just the label
        ("arxiv:2501.00001#", "Ward 2025"),
        ("arxiv:2501.00001#\\emph{sec}‮<b>\x00", "Ward 2025, sec<b>"),
        ("arxiv:2501.00001#" + "x" * 500, "Ward 2025, " + "x" * 40),
        ("arxiv:2599.99999#abstract", "arxiv:2599.99999#abstract"),  # unknown: plain
    ],
)
def test_anchor(passage: str, expected: str) -> None:
    cites = Citations.from_papers([paper("arxiv:2501.00001", authors=["A Ward"], year=2025)])
    assert cites.anchor(passage) == expected


def test_hostile_location_is_safe_in_panel_and_chat() -> None:
    from panel_model import _quote

    hostile = "arxiv:2501.00001#[x](https://evil.example/a)‮"
    cites = Citations.from_papers([paper("arxiv:2501.00001", authors=["A Ward"], year=2025)])
    q = SimpleNamespace(passage_id=hostile, text="t", verified=True)
    item = _quote(q, cites)
    assert panel_text(item.source, 200) == item.source and "‮" not in item.source
    assert item.passage_id.startswith("arxiv:2501.00001#")
    assert "](" not in escape_md(cites.anchor(hostile)).replace("\\](", "")


def _assessment_for(pid: str) -> Any:
    out = novelty_out(
        closest_work=[
            closest_work_data(
                paper_id=pid, quotes=[{"passage_id": f"{pid}#abstract", "quote": "q"}]
            )
        ]
    )
    return assessment(judgement=out, judged_paper_ids=[pid])


def test_quote_anchor_in_panel_and_chat_uses_the_label_and_keeps_the_id_for_developers() -> None:
    from contract_factories import PASSAGE_A

    a = assessment(
        judgement=novelty_out(
            closest_work=[closest_work_data(quotes=[{"passage_id": PASSAGE_A, "quote": "q"}])]
        )
    )
    cites = Citations.from_papers([paper(PAPER_A, authors=["Alice Ward"], year=2025)])
    gate = build_gate1_view(gate1_request(assessment=a))
    q = with_gate1(start_view("i"), gate, cites).verdict.evidence[0].quotes[0]  # type: ignore[union-attr]
    assert q.source == "Ward 2025, 0" and q.passage_id == PASSAGE_A
    user = gate1_markdown(gate, cite=cites)
    dev = gate1_markdown(gate, developer=True, cite=cites)
    assert "(Ward 2025, 0)" in user and escape_md(PAPER_A) not in user.replace(
        escape_md(PASSAGE_A), ""
    )
    assert f"(Ward 2025, 0 ({escape_md(PASSAGE_A)}))" in dev
    plain = gate1_markdown(gate)
    assert escape_md(PASSAGE_A) in plain


def test_suffixes_only_among_the_papers_shown() -> None:
    a = paper("arxiv:2501.00001", authors=["Alice Ward"], year=2025)
    b = paper("arxiv:2501.00002", authors=["Alice Ward"], year=2025)
    c = paper("arxiv:2501.00003", authors=["Alice Ward"], year=2025)
    all_ = Citations.from_papers([a, b, c])
    assert all_.label("arxiv:2501.00001") == "Ward 2025a"  # everything retrieved: ambiguous
    one = all_.scoped(["arxiv:2501.00002"])
    assert one.label("arxiv:2501.00002") == "Ward 2025"  # a lone Ward paper is shown
    two = all_.scoped(["arxiv:2501.00001", "arxiv:2501.00003"])
    assert (two.label("arxiv:2501.00001"), two.label("arxiv:2501.00003")) == (
        "Ward 2025a",
        "Ward 2025b",
    )
    assert Citations.from_papers([a, b], shown=[]).label("arxiv:2501.00001") == "Ward 2025"


def test_store_scopes_labels_to_the_gate_evidence() -> None:
    store = CitationStore()
    store.set_papers(
        [
            paper("arxiv:2501.00001", authors=["Alice Ward"], year=2025),
            paper("arxiv:2501.00002", authors=["Alice Ward"], year=2025),
        ]
    )
    assert store.for_display(["arxiv:2501.00002"]).label("arxiv:2501.00002") == "Ward 2025"


def test_a_prose_only_paper_never_shares_a_label_with_a_shown_paper() -> None:
    a = paper("arxiv:2501.00001", authors=["Alice Ward", "Cy Fox"], year=2025)
    b = paper("arxiv:2501.00002", authors=["Alice Ward", "Cy Fox"], year=2025)
    text = "Unlike arxiv:2501.00002, we use TVAE."
    for papers in ([a, b], [b, a]):
        base = Citations.from_papers(papers)
        scoped = base.scoped(["arxiv:2501.00001"], [text])
        la, lb = scoped.label("arxiv:2501.00001"), scoped.label("arxiv:2501.00002")
        assert la != lb and {la, lb} == {"Ward and Fox 2025a", "Ward and Fox 2025b"}
        assert scoped.apply(text) == f"Unlike ({lb}), we use TVAE."
        again = base.scoped(["arxiv:2501.00001"], [text])  # deterministic
        assert (again.label("arxiv:2501.00001"), again.label("arxiv:2501.00002")) == (la, lb)
    # not named in any text: the shown paper stays unsuffixed; the other one is unlabelled-ambiguous
    lone = Citations.from_papers([a, b]).scoped(["arxiv:2501.00001"], ["no ids"])
    assert lone.label("arxiv:2501.00001") == "Ward and Fox 2025"


def test_alt_id_mentions_count_as_references() -> None:
    a = paper("arxiv:2501.00001", authors=["Alice Ward"], year=2025)
    b = paper("arxiv:2501.00002", alt_ids=["doi:10.1234/b"], authors=["Alice Ward"], year=2025)
    s = Citations.from_papers([a, b]).scoped(["arxiv:2501.00001"], ["see doi:10.1234/b"])
    assert s.label("arxiv:2501.00001") != s.label("arxiv:2501.00002")
    assert s.label("doi:10.1234/b") == s.label("arxiv:2501.00002")


def test_the_gate_closures_name_prose_papers_in_the_scope() -> None:
    from shown import card_texts, evidence_texts, gate1_texts

    a = _assessment()
    gate = build_gate1_view(gate1_request(assessment=a))
    assert PAPER_B in " ".join(gate1_texts(gate))
    assert PAPER_B in " ".join(evidence_texts(gate.evidence))
    assert PAPER_B in " ".join(card_texts(build_card(mia_request(assessment=a))))
