"""Literature workers (Send fan-out, tool loop), merge and judge context, end to end.

Sources are fakes implementing Stream B's SourceClient protocol; no index, no network.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import contract_factories as f
import planner_fakes as pf
import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langgraph.types import Command
from pydantic import SecretStr

from mlsec_planner.agent.planner import nodes, routing
from mlsec_planner.agent.planner.builder import build_graph, initial_state
from mlsec_planner.agent.planner.checkpoint import make_checkpointer
from mlsec_planner.agent.planner.deps import (
    BudgetGuardDeps,
    CriticDeps,
    DesignerDeps,
    Gate1Deps,
    Gate2Deps,
    GraphDeps,
    JudgeContextDeps,
    JudgeDeps,
    LiteratureWorkerDeps,
    MergeDeps,
    PlannerDeps,
    WriterDeps,
)
from mlsec_planner.agent.planner.llm_client import tool_schemas_json
from mlsec_planner.agent.planner.worker_tools import worker_tools
from mlsec_planner.config import Settings
from mlsec_planner.contracts import (
    MAX_WORKERS,
    Gate1Decision,
    PlanOut,
    RunStatus,
    SearchRequest,
    SearchResponse,
    Source,
    Verdict,
    WorkerTask,
)
from mlsec_planner.events import NullSink
from mlsec_planner.tools.sources.base import SourceClient

_SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]
# These tests are about the path before design; they must not inherit design_enabled from
# config/settings.yaml (spec 2026-12-15-tests-design-enabled).
SETTINGS = _SETTINGS.model_copy(
    update={"planner": _SETTINGS.planner.model_copy(update={"design_enabled": False})}
)
SINK = NullSink()
TOOL = "search_local_kb"
CAP = SETTINGS.planner.lit_top_k


def kb_response(req: SearchRequest, *pairs: tuple[str, str]) -> SearchResponse:
    """(paper_id, text) pairs -> one paper + one chunk passage each."""
    return SearchResponse(
        source=Source.LOCAL_KB,
        request=req,
        papers=[f.paper(pid) for pid, _ in pairs],
        passages=[
            f.passage(f"{pid}#0", pid, text, score=1.0 - i / 10)
            for i, (pid, text) in enumerate(pairs)
        ],
    )


def search_then_stop(query: str = "membership inference tabular") -> Any:
    """LLM: one search on the first step, then a final answer."""

    def respond(messages: list[BaseMessage]) -> AIMessage:
        if isinstance(messages[-1], HumanMessage):
            return pf.tool_call(TOOL, {"query": query}, "c1")
        return pf.final_answer()

    return respond


def worker(respond: Any, source: Any, **task_over: Any) -> tuple[dict[str, Any], pf.RespondingChat]:
    llm, chat = pf.responding_tool_llm_deps(respond)
    deps = LiteratureWorkerDeps(SETTINGS, llm, [source], SINK, prompts=pf.PROMPTS)
    return nodes.literature_worker_node(f.worker_task(**task_over), deps), chat


def ok_source(*pairs: tuple[str, str]) -> pf.FakeSource:
    return pf.FakeSource(Source.LOCAL_KB, lambda req: kb_response(req, *pairs))


# --------------------------------------------------------------------------- worker_sends


def three_questions() -> PlanOut:
    return f.plan_out(sub_questions=[f.sub_question(q) for q in ("q1", "q2", "q3")])


def test_fake_source_implements_stream_b_protocol() -> None:
    assert isinstance(ok_source(), SourceClient)


def test_one_send_per_sub_question_with_budget_split() -> None:
    plan = f.research_plan(plan=three_questions(), avoid_paper_ids=[f.PAPER_B])
    state = f.planner_state(
        plans=[plan], budget_usd=0.1, llm_calls=[f.llm_call(usd=0.01)], findings=[]
    )
    sends = routing.worker_sends(state, max_tool_calls=4)
    assert [s.node for s in sends] == ["literature_worker"] * 3
    tasks: list[WorkerTask] = [s.arg for s in sends]
    assert [t.sub_question.id for t in tasks] == ["q1", "q2", "q3"]
    for t in tasks:
        assert t.budget_usd_remaining == pytest.approx(0.09 / 3)
        assert (t.max_tool_calls, t.round, t.pivot) == (4, 0, 0)
        assert t.exclude_paper_ids == [f.PAPER_B]


def test_worker_cap_is_enforced_in_code() -> None:
    """A plan with more sub-questions than MAX_WORKERS (bypassing PlanOut validation, as
    a future edit path might) still fans out to at most MAX_WORKERS workers."""
    qs = [f.sub_question(q) for q in ("q1", "q2", "q3")] + [
        f.sub_question("q3").model_copy(update={"id": "q4"})
    ]
    oversized = PlanOut.model_construct(**(three_questions().__dict__ | {"sub_questions": qs}))
    plan = f.research_plan().model_copy(update={"plan": oversized})
    sends = routing.worker_sends(f.planner_state(plans=[plan], findings=[]), max_tool_calls=2)
    assert len(sends) == MAX_WORKERS
    assert sends[0].arg.budget_usd_remaining == pytest.approx((1.0 - 0.001) / MAX_WORKERS)


def test_round_counts_merged_rounds_of_this_pivot_only() -> None:
    state = f.planner_state(findings=[f.findings(pivot=0, round=0), f.findings(pivot=1)])
    assert routing.worker_sends(state, max_tool_calls=2)[0].arg.round == 1


# --------------------------------------------------------------------------- worker


def test_worker_searches_and_collects_findings() -> None:
    source = ok_source((f.PAPER_A, f.TEXT_A))
    out, chat = worker(search_then_stop(), source)
    [found] = out["findings"]
    assert [p.paper_id for p in found.papers] == [f.PAPER_A]
    assert [p.text for p in found.passages] == [f.TEXT_A]
    assert found.queries_run == [(Source.LOCAL_KB, "membership inference tabular")]
    assert found.sources_ok == [Source.LOCAL_KB]
    assert (found.sub_question_id, found.pivot, found.round) == ("q1", 0, 0)
    assert out["errors"] == [] and found.errors == []
    assert len(out["llm_calls"]) == 2
    assert {c.node for c in out["llm_calls"]} == {"literature_worker"}
    assert "status" not in out  # parallel workers never write status
    tool_msg = chat.requests[1][-1]
    assert isinstance(tool_msg, ToolMessage)
    assert tool_msg.tool_call_id == "c1"
    assert f.TEXT_A in str(tool_msg.content)
    assert str(tool_msg.content).count("<<SRC-") == 1  # retrieved text only spotlighted


def test_worker_caps_max_results_and_drops_topic() -> None:
    source = ok_source()
    args = {"query": "membership inference", "max_results": 25, "topic": "unlearning"}

    def respond(messages: list[BaseMessage]) -> AIMessage:
        if isinstance(messages[-1], HumanMessage):
            return pf.tool_call(TOOL, args, "c1")
        return pf.final_answer()

    worker(respond, source)
    [req] = source.requests
    assert (req.max_results, req.topic) == (min(25, CAP), None)


def test_invalid_arguments_never_reach_the_source() -> None:
    source = ok_source()

    def respond(messages: list[BaseMessage]) -> AIMessage:
        if isinstance(messages[-1], HumanMessage):
            return pf.tool_call(TOOL, {"query": "ab", "max_results": 99}, "c1")
        return pf.final_answer()

    out, chat = worker(respond, source)
    assert source.requests == []
    msg = str(chat.requests[1][-1].content)
    assert '"status": "invalid_arguments"' in msg
    assert "99" not in msg  # problems, not submitted values
    assert out["findings"][0].queries_run == []


def test_unknown_tool_is_reported_to_the_llm() -> None:
    def respond(messages: list[BaseMessage]) -> AIMessage:
        if isinstance(messages[-1], HumanMessage):
            return pf.tool_call("search_everything", {"query": "anything"}, "c1")
        return pf.final_answer()

    _, chat = worker(respond, ok_source())
    assert '"status": "unknown_tool"' in str(chat.requests[1][-1].content)


def test_source_error_is_a_tool_error_and_a_failed_source() -> None:
    err = f.tool_error(source=Source.LOCAL_KB, kind="timeout", message="secret upstream body")
    failing = pf.FakeSource(
        Source.LOCAL_KB, lambda req: SearchResponse(source=Source.LOCAL_KB, request=req, error=err)
    )
    out, chat = worker(search_then_stop(), failing)
    [found] = out["findings"]
    assert found.errors == [err] and out["errors"] == [err]
    assert found.sources_ok == []
    msg = str(chat.requests[1][-1].content)
    assert '"kind": "timeout"' in msg
    assert "secret upstream body" not in msg  # source messages never reach the LLM


def test_source_that_raises_becomes_a_tool_error() -> None:
    def boom(req: SearchRequest) -> SearchResponse:
        raise RuntimeError("bug in a source")

    out, _ = worker(search_then_stop(), pf.FakeSource(Source.LOCAL_KB, boom))
    [err] = out["errors"]
    assert (err.source, err.kind, err.retryable) == (Source.LOCAL_KB, "http", False)


def test_tool_call_limit_stops_without_another_llm_call() -> None:
    def always_search(messages: list[BaseMessage]) -> AIMessage:
        n = sum(isinstance(m, ToolMessage) for m in messages)
        return pf.tool_call(TOOL, {"query": f"query number {n}"}, f"c{n}")

    source = ok_source()
    out, chat = worker(always_search, source, max_tool_calls=3)
    assert len(source.requests) == 3
    assert len(chat.requests) == 3  # one LLM step per tool call, none after the limit
    assert len(out["findings"][0].queries_run) == 3


def test_extra_parallel_tool_calls_beyond_the_limit_are_not_run() -> None:
    def burst(messages: list[BaseMessage]) -> AIMessage:
        return AIMessage(
            content="",
            tool_calls=[
                {"name": TOOL, "args": {"query": f"parallel query {i}"}, "id": f"c{i}"}
                for i in range(5)
            ],
        )

    source = ok_source()
    worker(burst, source, max_tool_calls=2)
    assert [r.query for r in source.requests] == ["parallel query 0", "parallel query 1"]


def test_worker_stops_at_its_budget_share_and_keeps_findings() -> None:
    """Step 1 fits the share and costs most of it; step 2 is refused."""

    def respond(messages: list[BaseMessage]) -> AIMessage:
        if isinstance(messages[-1], HumanMessage):
            return pf.tool_call(TOOL, {"query": "membership inference"}, "c1", tokens=1000)
        return pf.final_answer()

    source = ok_source((f.PAPER_A, f.TEXT_A))
    out, chat = worker(respond, source, budget_usd_remaining=0.006)
    assert len(chat.requests) == 1
    assert len(out["llm_calls"]) == 1
    assert [p.paper_id for p in out["findings"][0].papers] == [f.PAPER_A]
    assert "status" not in out


def test_excluded_papers_are_dropped() -> None:
    source = ok_source((f.PAPER_A, f.TEXT_A), (f.PAPER_B, f.TEXT_B))
    out, chat = worker(search_then_stop(), source, exclude_paper_ids=[f.PAPER_A])
    [found] = out["findings"]
    assert [p.paper_id for p in found.papers] == [f.PAPER_B]
    assert {p.paper_id for p in found.passages} == {f.PAPER_B}
    assert f.TEXT_A not in str(chat.requests[1][-1].content)


def test_worker_tools_use_search_request_schema() -> None:
    [tool] = worker_tools([ok_source()])
    assert tool["function"]["name"] == TOOL
    assert tool["function"]["parameters"] == SearchRequest.model_json_schema()
    assert "SearchRequest" in tool_schemas_json([tool])


# --------------------------------------------------------------------------- merge


def test_merge_dedupes_across_workers_and_filters_pivot() -> None:
    alias = f.paper("local:paper_a_preprint", alt_ids=[f.PAPER_A])
    w1 = f.findings(sub_question_id="q1", papers=[f.paper(f.PAPER_A)], passages=[f.passage()])
    w2 = f.findings(
        sub_question_id="q2",
        papers=[alias, f.paper(f.PAPER_B)],
        passages=[f.passage(f.PASSAGE_B, f.PAPER_B, f.TEXT_B)],
        errors=[f.tool_error(source=Source.SEMANTIC_SCHOLAR)],
        sources_ok=[Source.LOCAL_KB],
    )
    old = f.findings(pivot=1, papers=[f.paper("local:old_pivot")], passages=[])
    plan = f.research_plan(pivot=0)
    out = nodes.merge_node(
        f.planner_state(plans=[plan], findings=[w1, w2, old]), MergeDeps(SETTINGS, SINK)
    )
    lit = out["literature"]
    assert [p.paper_id for p in lit.papers] == [f.PAPER_A, f.PAPER_B]  # alias merged
    assert "local:old_pivot" not in {p.paper_id for p in lit.papers}
    assert lit.sources_ok == [Source.LOCAL_KB]
    assert lit.sources_failed == [Source.SEMANTIC_SCHOLAR]
    assert (lit.pivot, lit.rounds, lit.new_papers_last_round) == (0, 1, 2)
    assert out["lit_round"] == 1


# --------------------------------------------------------------------------- judge context


def test_judge_context_caps_ranks_and_keeps_retrieved_separately() -> None:
    papers = [f.paper(f"local:p{i}") for i in range(5)] + [f.paper("local:no_text")]
    passages = [
        f.passage(f"local:p{i}#{j}", f"local:p{i}", f"text {i} {j} " * 3, score=i + j / 10)
        for i in range(5)
        for j in range(4)
    ]
    literature = f.merged(papers=papers, passages=passages)
    cfg = SETTINGS.planner.model_copy(
        update={"judge_max_papers": 3, "judge_max_passages_per_paper": 2}
    )
    settings = SETTINGS.model_copy(update={"planner": cfg})
    state = f.planner_state(literature=literature, judge_context=None)
    ctx = nodes.build_judge_context(state, JudgeContextDeps(settings, SINK))["judge_context"]
    assert [p.paper_id for p in ctx.papers] == ["local:p4", "local:p3", "local:p2"]
    assert [p.passage_id for p in ctx.passages] == [
        "local:p4#3",
        "local:p4#2",
        "local:p3#3",
        "local:p3#2",
        "local:p2#3",
        "local:p2#2",
    ]
    assert len(state["literature"].papers) == 6  # retrieved stays as it was


# --------------------------------------------------------------------------- end to end


def test_planner_to_writer_end_to_end(tmp_path: Path) -> None:
    """Planner -> Gate 1 -> 2 parallel workers -> merge -> judge context -> judge -> writer,
    through the SQLite checkpointer (Send payloads and findings serialised strictly)."""
    # Chris's decision (A2.2): another round needs >= 3 new papers; this run finds 2.
    planner_cfg = SETTINGS.planner.model_copy(update={"saturation_min_new_papers": 3})
    settings = SETTINGS.model_copy(update={"planner": planner_cfg})
    planner, _ = pf.llm_deps([pf.structured_reply(f.plan_out())])
    tools = worker_tools([ok_source()])
    worker_llm, worker_chat = pf.responding_tool_llm_deps(
        search_then_stop(), tool_schemas_json=tool_schemas_json(tools)
    )
    judgement = f.novelty_out(
        verdict=Verdict.PARTIALLY_DONE,
        closest_work=[
            f.closest_work_data(quotes=[{"passage_id": f"{f.PAPER_A}#0", "quote": f.QUOTE_A}])
        ],
    )
    judge, judge_chat = pf.llm_deps([pf.structured_reply(judgement)])
    source = ok_source((f.PAPER_A, f.TEXT_A), (f.PAPER_B, f.TEXT_B))
    saver = make_checkpointer(tmp_path / "cp.sqlite")
    deps = GraphDeps(
        planner=PlannerDeps(settings, planner, SINK, prompts=pf.PROMPTS),
        gate1=Gate1Deps(SINK),
        literature_worker=LiteratureWorkerDeps(
            settings, worker_llm, [source], SINK, prompts=pf.PROMPTS
        ),
        merge=MergeDeps(settings, SINK),
        judge_context=JudgeContextDeps(settings, SINK),
        judge=JudgeDeps(settings, judge, SINK, prompts=pf.PROMPTS),
        designer=DesignerDeps(settings, judge, SINK),
        critic=CriticDeps(settings, judge, SINK),
        gate2=Gate2Deps(SINK),
        writer=WriterDeps(settings, SINK),
        budget_guard=BudgetGuardDeps(settings, SINK, worker_llm, judge, prompts=pf.PROMPTS),
        checkpointer=saver,
    )
    graph = build_graph(deps)
    cfg = {"configurable": {"thread_id": "e2e"}}
    graph.invoke(
        initial_state(settings, run_id="run-1", idea="Gen-LRA vs TVAE", budget_usd=0.15), cfg
    )
    final = graph.invoke(Command(resume=Gate1Decision(action="continue")), cfg)

    assert final["status"] == RunStatus.COMPLETED
    assert len(source.requests) == 2  # one search per worker
    assert len(worker_chat.requests) == 4  # two steps per worker
    assert len(judge_chat.requests) == 1
    assert {f_.sub_question_id for f_ in final["findings"]} == {"q1", "q2"}
    assert [p.paper_id for p in final["literature"].papers] == [f.PAPER_A, f.PAPER_B]
    assert [p.paper_id for p in final["judge_context"].papers] == [f.PAPER_A, f.PAPER_B]
    a = final["assessment"]
    assert a.verified and a.n_papers_retrieved == 2 and a.judged_paper_ids == [f.PAPER_A, f.PAPER_B]
    report = final["report"]
    assert report.n_llm_calls == 1 + 4 + 1
    assert report.cost_usd == pytest.approx(sum(c.usd for c in final["llm_calls"]))
    saver.conn.close()


def test_merge_source_with_one_failed_query_is_only_failed() -> None:
    """local_kb answered one worker and failed for another: unavailable, never also ok."""
    ok = f.findings(sub_question_id="q1", sources_ok=[Source.LOCAL_KB])
    broken = f.findings(
        sub_question_id="q2",
        papers=[],
        passages=[],
        sources_ok=[Source.LOCAL_KB, Source.SEMANTIC_SCHOLAR],
        errors=[f.tool_error(source=Source.LOCAL_KB)],
    )
    out = nodes.merge_node(
        f.planner_state(plans=[f.research_plan()], findings=[ok, broken]),
        MergeDeps(SETTINGS, SINK),
    )
    lit = out["literature"]
    assert lit.sources_failed == [Source.LOCAL_KB]
    assert lit.sources_ok == [Source.SEMANTIC_SCHOLAR]
    assert not set(lit.sources_ok) & set(lit.sources_failed)


def test_merge_only_source_failed_once_gives_no_ok_sources() -> None:
    one = f.findings(sources_ok=[Source.LOCAL_KB], errors=[f.tool_error(source=Source.LOCAL_KB)])
    out = nodes.merge_node(
        f.planner_state(plans=[f.research_plan()], findings=[one]), MergeDeps(SETTINGS, SINK)
    )
    lit = out["literature"]
    assert (lit.sources_ok, lit.sources_failed) == ([], [Source.LOCAL_KB])


# ------------------------------------------------------------------ replay key per round


def first_request_key(**task_over: Any) -> str:
    from mlsec_planner.llm_replay import request_key

    _, chat = worker(lambda messages: pf.final_answer(), ok_source(), **task_over)
    return request_key("m", chat._calls[0], {}, "v")


def test_worker_first_request_key_is_stable_and_differs_per_round_and_pivot() -> None:
    """Demo replay: the key is the request. Rounds of one worker used to send the same first
    request, so a recording kept only the last round's answer and the follow-up requests of
    earlier rounds missed on replay."""
    assert first_request_key() == first_request_key()
    keys = {
        first_request_key(round=0),
        first_request_key(round=1),
        first_request_key(round=2),
        first_request_key(pivot=1, round=0),
    }
    assert len(keys) == 4


def test_worker_round_zero_prompt_is_unchanged() -> None:
    _, chat = worker(lambda messages: pf.final_answer(), ok_source())
    assert "Search round" not in str(chat._calls[0][1].content)
