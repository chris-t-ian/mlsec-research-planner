"""A2.2 literature saturation loop: another round after a merge while the last round added
>= saturation_min_new_papers new unique papers, rounds < max_lit_rounds and the budget allows
it. Offline: fake sources, scripted LLMs, the real graph and SQLite checkpointer."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import contract_factories as f
import planner_fakes as pf
import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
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
    Gate1Decision,
    RunStatus,
    SearchRequest,
    SearchResponse,
    Source,
    Verdict,
)
from mlsec_planner.events import RecordingSink

_SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]
# These tests are about the path before design; they must not inherit design_enabled from
# config/settings.yaml (spec 2026-12-15-tests-design-enabled).
SETTINGS = _SETTINGS.model_copy(
    update={"planner": _SETTINGS.planner.model_copy(update={"design_enabled": False})}
)
TOOL = "search_local_kb"
WORKERS = 2  # f.plan_out() has two sub-questions


def settings(min_new: int = 3, max_rounds: int = 3) -> Settings:
    cfg = SETTINGS.planner.model_copy(
        update={"saturation_min_new_papers": min_new, "max_lit_rounds": max_rounds}
    )
    return SETTINGS.model_copy(update={"planner": cfg})


# --------------------------------------------------------------------------- routing


def lit(**over: Any) -> Any:
    return f.planner_state(literature=f.merged(**over))


@pytest.mark.parametrize(
    ("over", "fits", "reason"),
    [
        ({"rounds": 1, "saturated": False}, True, "continue"),
        ({"rounds": 2, "saturated": False}, True, "continue"),
        ({"rounds": 3, "saturated": False}, True, "max_rounds"),
        ({"rounds": 1, "saturated": True}, True, "saturated"),
        ({"rounds": 1, "saturated": False}, False, "budget"),
    ],
)
def test_stop_reason(over: dict[str, Any], fits: bool, reason: str) -> None:
    state = lit(**over)
    assert routing.literature_stop_reason(state, max_rounds=3, budget_fits=fits) == reason
    expected = "literature_worker" if reason == "continue" else "build_judge_context"
    assert routing.after_merge(state, max_rounds=3, budget_fits=fits) == expected


def test_no_literature_or_final_status_goes_on_to_the_judge_context() -> None:
    assert routing.after_merge(f.planner_state(literature=None), max_rounds=3) == (
        "build_judge_context"
    )
    state = f.planner_state(status=RunStatus.BUDGET_EXHAUSTED)
    assert routing.after_merge(state, max_rounds=3) == "build_judge_context"


def test_later_rounds_exclude_the_papers_found_so_far() -> None:
    plan = f.research_plan(avoid_paper_ids=[f.PAPER_B])
    alias = f.paper("local:found", alt_ids=["arxiv:2401.00001"])
    state = f.planner_state(
        plans=[plan],
        findings=[f.findings(round=0)],
        literature=f.merged(papers=[f.paper(f.PAPER_A), alias]),
    )
    tasks = [s.arg for s in routing.worker_sends(state, max_tool_calls=3)]
    assert {t.round for t in tasks} == {1}
    for t in tasks:
        assert t.exclude_paper_ids == [f.PAPER_B, f.PAPER_A, "local:found", "arxiv:2401.00001"]


def test_first_round_excludes_only_the_plans_avoid_list() -> None:
    state = f.planner_state(
        plans=[f.research_plan(avoid_paper_ids=[f.PAPER_B])], findings=[], literature=f.merged()
    )
    assert routing.worker_sends(state, max_tool_calls=3)[0].arg.exclude_paper_ids == [f.PAPER_B]


def test_merge_counts_new_papers_across_rounds_after_dedupe() -> None:
    alias = f.paper("local:alias", alt_ids=[f.PAPER_A])
    r0 = f.findings(round=0, papers=[f.paper(f.PAPER_A)], passages=[])
    r1 = f.findings(round=1, papers=[alias, f.paper(f.PAPER_B), f.paper("local:c")], passages=[])
    for min_new, saturated in ((2, False), (3, True)):
        out = nodes.merge_node(
            f.planner_state(plans=[f.research_plan()], findings=[r0, r1]),
            MergeDeps(settings(min_new), RecordingSink()),
        )
        merged = out["literature"]
        # alias of PAPER_A is not new: only PAPER_B and local:c count
        assert (merged.rounds, merged.new_papers_last_round) == (2, 2)
        assert merged.saturated is saturated
        assert len(merged.papers) == 3


def test_merge_counts_canonical_ids_when_a_new_record_merges_two_old_papers() -> None:
    # round 0 has two distinct papers; the round-1 record links both (dedupe merges them),
    # so the merged list shrinks: len(papers) - len(before) would be -1, new papers are 0.
    r0 = f.findings(round=0, papers=[f.paper(f.PAPER_A), f.paper(f.PAPER_B)], passages=[])
    bridge = f.paper("local:bridge", alt_ids=[f.PAPER_A, f.PAPER_B])
    r1 = f.findings(round=1, papers=[bridge], passages=[])
    out = nodes.merge_node(
        f.planner_state(plans=[f.research_plan()], findings=[r0, r1]),
        MergeDeps(settings(1), RecordingSink()),
    )
    merged = out["literature"]
    assert len(merged.papers) == 1
    assert merged.new_papers_last_round == 0 and merged.saturated is True


# --------------------------------------------------------------------------- graph


class Run:
    def __init__(self, tmp_path: Path, new_per_worker: list[int], cfg: Settings) -> None:
        self.new_per_worker = new_per_worker
        self.sink = RecordingSink()
        self.source = pf.FakeSource(Source.LOCAL_KB, self.respond)
        planner, _ = pf.llm_deps([pf.structured_reply(f.plan_out())])
        tools = worker_tools([self.source])

        def respond(messages: list[BaseMessage]) -> AIMessage:
            if isinstance(messages[-1], HumanMessage):
                return pf.tool_call(TOOL, {"query": "membership inference"}, "c1")
            return pf.final_answer()

        worker_llm, _ = pf.responding_tool_llm_deps(
            respond, tool_schemas_json=tool_schemas_json(tools)
        )
        judgement = f.novelty_out(
            verdict=Verdict.PARTIALLY_DONE,
            closest_work=[
                f.closest_work_data(
                    paper_id="local:c0p0",
                    quotes=[{"passage_id": "local:c0p0#0", "quote": f.QUOTE_A}],
                )
            ],
        )
        judge, self.judge_chat = pf.llm_deps([pf.structured_reply(judgement)])
        self.saver = make_checkpointer(tmp_path / "cp.sqlite")
        deps = GraphDeps(
            planner=PlannerDeps(cfg, planner, self.sink, prompts=pf.PROMPTS),
            gate1=Gate1Deps(self.sink),
            literature_worker=LiteratureWorkerDeps(
                cfg, worker_llm, [self.source], self.sink, prompts=pf.PROMPTS
            ),
            merge=MergeDeps(cfg, self.sink),
            judge_context=JudgeContextDeps(cfg, self.sink),
            judge=JudgeDeps(cfg, judge, self.sink, prompts=pf.PROMPTS),
            designer=DesignerDeps(cfg, judge, self.sink),
            critic=CriticDeps(cfg, judge, self.sink),
            gate2=Gate2Deps(self.sink),
            writer=WriterDeps(cfg, self.sink),
            budget_guard=BudgetGuardDeps(cfg, self.sink, worker_llm, judge, prompts=pf.PROMPTS),
            checkpointer=self.saver,
        )
        self.graph = build_graph(deps)
        self.cfg = {"configurable": {"thread_id": "t"}}
        self.state = initial_state(cfg, run_id="run-1", idea="Gen-LRA vs TVAE", budget_usd=0.15)

    def respond(self, req: SearchRequest) -> SearchResponse:
        """Each search returns new_per_worker[round] new papers plus the very first paper
        again in later rounds (a duplicate across rounds)."""
        idx = len(self.source.requests) - 1
        rnd = min(idx // WORKERS, len(self.new_per_worker) - 1)
        ids = [f"local:c{idx}p{k}" for k in range(self.new_per_worker[rnd])]
        if rnd > 0:
            ids.append("local:c0p0")
        return SearchResponse(
            source=Source.LOCAL_KB,
            request=req,
            papers=[f.paper(i) for i in ids],
            passages=[f.passage(f"{i}#0", i, f.TEXT_A) for i in ids],
        )

    def go(self) -> dict[str, Any]:
        try:
            self.graph.invoke(self.state, self.cfg)
            return self.graph.invoke(Command(resume=Gate1Decision(action="continue")), self.cfg)
        finally:
            self.saver.conn.close()

    def round_events(self) -> list[Any]:
        return [
            e
            for e in self.sink.events
            if e.kind == "step_finished" and e.data["step_id"] == "literature_round"
        ]


def rounds_of(final: dict[str, Any]) -> list[int]:
    return sorted({f_.round for f_ in final["findings"]})


def test_three_round_cap(tmp_path: Path) -> None:
    run = Run(tmp_path, [2, 2, 2, 2], settings())  # 2 workers x 2 = 4 new papers each round
    final = run.go()
    assert rounds_of(final) == [0, 1, 2]
    assert final["lit_round"] == 3 and final["literature"].rounds == 3
    assert len(run.source.requests) == 3 * WORKERS
    assert final["status"] == RunStatus.COMPLETED
    ids = [p.paper_id for p in final["literature"].papers]
    assert len(ids) == len(set(ids)) == 12  # the repeated paper is excluded by the workers
    assert [e.data["output"]["reason"] for e in run.round_events()] == [
        "continue",
        "continue",
        "max_rounds",
    ]
    assert len(run.judge_chat.requests) == 1


def test_configured_cap_is_used(tmp_path: Path) -> None:
    run = Run(tmp_path, [2, 2, 2], settings(max_rounds=2))
    assert rounds_of(run.go()) == [0, 1]


def test_fewer_than_three_new_papers_stops(tmp_path: Path) -> None:
    run = Run(tmp_path, [2, 1, 2], settings())  # round 0: 4 new, round 1: 2 new (< 3)
    final = run.go()
    assert rounds_of(final) == [0, 1]
    assert final["literature"].new_papers_last_round == 2 and final["literature"].saturated
    events = run.round_events()
    assert [e.data["output"]["reason"] for e in events] == ["continue", "saturated"]
    assert events[1].data["metadata"] == {
        "rounds": 2,
        "new_papers_last_round": 2,
        "max_rounds": 3,
    }
    assert final["assessment"] is not None


def test_first_round_that_is_already_saturated_makes_no_second_round(tmp_path: Path) -> None:
    run = Run(tmp_path, [1, 1], settings())  # 2 new papers in round 0
    final = run.go()
    assert rounds_of(final) == [0]
    assert [e.data["output"]["another_round"] for e in run.round_events()] == [False]


def test_budget_guard_stop_goes_on_to_the_judge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = nodes.phase_fits
    seen: list[str] = []

    def fits(state: Any, deps: Any, phase: str) -> tuple[bool, float, float]:
        seen.append(phase)
        if phase == "literature" and seen.count("literature") > 1:  # after the first round
            return False, 1.0, 0.0
        return real(state, deps, phase)

    monkeypatch.setattr(nodes, "phase_fits", fits)
    run = Run(tmp_path, [2, 2, 2], settings())
    final = run.go()
    assert rounds_of(final) == [0]
    assert final["status"] == RunStatus.COMPLETED  # judged with what was found
    assert final["assessment"] is not None
    [event] = run.round_events()
    assert event.data["output"] == {"another_round": False, "reason": "budget"}


def test_event_per_round_decision(tmp_path: Path) -> None:
    run = Run(tmp_path, [2, 2, 2], settings())
    run.go()
    started = [
        e
        for e in run.sink.events
        if e.kind == "step_started" and e.data["step_id"] == "literature_round"
    ]
    assert len(started) == len(run.round_events()) == 3
