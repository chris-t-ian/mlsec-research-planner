"""Critic node and its routing in the graph (A2.4, D34): SQLite checkpointer, strict msgpack.

Design blockers go back to the designer (the critic node increments `revisions`) until
MAX_REVISIONS; assessment blockers never route.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import contract_factories as f
import planner_fakes as pf
import pytest
from langgraph.types import Command
from pydantic import SecretStr

from mlsec_planner.agent.planner import nodes
from mlsec_planner.agent.planner.builder import build_graph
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
from mlsec_planner.agent.planner.designer_config import config_out_model
from mlsec_planner.config import Settings
from mlsec_planner.contracts import MAX_REVISIONS, Gate2Decision, Gate2Request, RunStatus
from mlsec_planner.events import NullSink
from mlsec_planner.experiments.estimate import EstimateCoefficients

SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]
MIA_OUT = config_out_model("mia_gen_lra")
CFG = {"configurable": {"thread_id": "t1"}}
BAD = {"baselines": ["dcr_diff"]}  # B1 blocker (dcr_diff only)


def round_(**config_over: Any) -> list[Any]:
    prose = pf.structured_reply(f.design_out())
    cfg = pf.structured_reply(f.design_out())
    args = f.mia_config_data(**config_over)
    cfg.tool_calls[0] = {"name": MIA_OUT.__name__, "args": args, "id": "c2"}
    return [prose, cfg]


def make(
    steps: list[Any],
    tmp_path: Path,
    *,
    design_enabled: bool = True,
    coefficients: EstimateCoefficients | None = None,
    critic: Any = None,
    sink: Any = None,
) -> tuple[Any, Any, Any]:
    sink = sink or NullSink()
    planner_cfg = SETTINGS.planner.model_copy(update={"design_enabled": design_enabled})
    settings = SETTINGS.model_copy(update={"planner": planner_cfg})
    planner, _ = pf.llm_deps([])
    worker, _ = pf.tool_llm_deps([])
    judge, _ = pf.llm_deps([])
    designer, chat = pf.llm_deps(steps)
    saver = make_checkpointer(tmp_path / "cp.sqlite")
    deps = GraphDeps(
        planner=PlannerDeps(settings, planner, sink, prompts=pf.PROMPTS),
        gate1=Gate1Deps(sink),
        literature_worker=LiteratureWorkerDeps(settings, worker, [], sink, prompts=pf.PROMPTS),
        merge=MergeDeps(settings, sink),
        judge_context=JudgeContextDeps(settings, sink),
        judge=JudgeDeps(settings, judge, sink, prompts=pf.PROMPTS),
        designer=DesignerDeps(
            settings, designer, sink, prompts=pf.PROMPTS, estimate_coefficients=coefficients
        ),
        critic=CriticDeps(settings, critic or pf.critic_llm_deps()[0], sink, prompts=pf.PROMPTS),
        gate2=Gate2Deps(sink),
        writer=WriterDeps(settings, sink),
        budget_guard=BudgetGuardDeps(
            settings, sink, worker, judge, prompts=pf.PROMPTS, designer_llm=designer
        ),
        checkpointer=saver,
    )
    return build_graph(deps), chat, saver


def run_to_gate2(g: Any, **state_over: Any) -> dict[str, Any]:
    seed = f.planner_state(
        design=None, critic=None, gate2=None, revisions=0, llm_calls=[], report=None, **state_over
    )
    g.update_state(CFG, seed, as_node="judge")
    return g.invoke(None, CFG)


def request_of(result: dict[str, Any]) -> Gate2Request:
    [intr] = result["__interrupt__"]
    assert isinstance(intr.value, Gate2Request)
    return intr.value


def test_design_blocker_goes_to_designer_then_gate2(tmp_path: Path) -> None:
    g, chat, saver = make(round_(**BAD) + round_(), tmp_path)
    request = request_of(run_to_gate2(g))
    assert request.design.revision == 1 and request.critic.revision == 1
    assert not request.critic.blocked
    assert g.get_state(CFG).values["revisions"] == 1
    assert request.revisions_left == MAX_REVISIONS - 1
    assert len(chat.requests) == 4  # two designer rounds, two calls each
    # the finding reaches the second design round only inside a spotlight block
    text = str(chat.requests[2][1].content)
    assert "B1:" in text and text.index("<<SRC-") < text.index("B1:")
    final = g.invoke(Command(resume=Gate2Decision(action="approve")), CFG)
    assert final["status"] == RunStatus.COMPLETED
    saver.conn.close()


def test_repeated_blockers_stop_at_max_revisions_and_show_at_gate2(tmp_path: Path) -> None:
    steps = [m for _ in range(MAX_REVISIONS + 1) for m in round_(**BAD)]
    g, chat, saver = make(steps, tmp_path)
    request = request_of(run_to_gate2(g))
    assert len(chat.requests) == 2 * (MAX_REVISIONS + 1)  # terminated, not unbounded
    assert request.design.revision == MAX_REVISIONS and request.revisions_left == 0
    assert request.critic.needs_redesign and request.critic.revision == MAX_REVISIONS
    assert g.get_state(CFG).values["revisions"] == MAX_REVISIONS
    assert g.get_state(CFG).next == ("gate2",)
    final = g.invoke(Command(resume=Gate2Decision(action="approve")), CFG)
    assert final["report"].critic is not None and final["report"].critic.blocked
    saver.conn.close()


def test_c2_uses_the_designers_coefficients_and_loop_ends(tmp_path: Path) -> None:
    coeffs = EstimateCoefficients(
        tvae_sec_per_epoch_per_1k_rows=1.0,
        ctgan_sec_per_epoch_per_1k_rows=1.0,
        attack_sec_per_target=1.0,
        gpu_usd_per_hour=1.0,
        cpu_hours_limit_local=1e-6,
        cpu_regime_max_members=1000,
    )
    steps = [m for _ in range(MAX_REVISIONS + 1) for m in round_()]
    g, chat, saver = make(steps, tmp_path, coefficients=coeffs)
    request = request_of(run_to_gate2(g))
    assert any(x.message.startswith("C2:") for x in request.critic.findings)
    assert len(chat.requests) == 2 * (MAX_REVISIONS + 1)
    saver.conn.close()


def test_assessment_blocker_never_routes(tmp_path: Path) -> None:
    cw = f.closest_work_data(
        quotes=[{"passage_id": f.PASSAGE_A, "quote": "not in the passage text"}]
    )
    bad = f.assessment(judgement=f.novelty_out(closest_work=[cw]))
    g, chat, saver = make(round_(), tmp_path)
    request = request_of(run_to_gate2(g, assessment=bad))
    assert len(chat.requests) == 2  # the designer ran once
    assert request.design.revision == 0 and g.get_state(CFG).values["revisions"] == 0
    blockers = [x for x in request.critic.findings if x.severity == "blocker"]
    assert blockers and all(x.target == "assessment" for x in blockers)
    assert not request.critic.needs_redesign
    saver.conn.close()


def test_clean_design_goes_straight_to_gate2(tmp_path: Path) -> None:
    g, chat, saver = make(round_(), tmp_path)
    request = request_of(run_to_gate2(g))
    assert request.critic.revision == 0 and len(chat.requests) == 2
    # C1 (no estimate coefficients) and T1 (MIA not runnable, contracts v1.0.6): warnings only
    assert [x.message[:3] for x in request.critic.findings] == ["C1:", "T1:"]
    saver.conn.close()


FLAG_OFF_NODES = {
    "__start__", "__end__", "planner", "gate1", "budget_literature", "literature_worker",
    "merge", "build_judge_context", "budget_judge", "judge", "writer",
}  # fmt: skip
FLAG_OFF_EDGES = {
    ("__start__", "planner"), ("planner", "gate1"), ("planner", "writer"),
    ("gate1", "planner"), ("gate1", "budget_literature"), ("gate1", "writer"),
    ("budget_literature", "literature_worker"), ("budget_literature", "writer"),
    ("literature_worker", "merge"), ("merge", "literature_worker"),
    ("merge", "build_judge_context"), ("build_judge_context", "budget_judge"),
    ("budget_judge", "judge"), ("budget_judge", "writer"),
    ("judge", "gate1"), ("judge", "writer"), ("writer", "__end__"),
}  # fmt: skip


def test_flag_off_graph_is_exactly_the_pre_design_graph(tmp_path: Path) -> None:
    g, _, saver = make([], tmp_path, design_enabled=False)
    graph = g.get_graph()
    assert set(graph.nodes) == FLAG_OFF_NODES
    assert {(e.source, e.target) for e in graph.edges} == FLAG_OFF_EDGES
    saver.conn.close()


def test_no_stand_in_left() -> None:
    assert not hasattr(nodes, "critic_interim_node")
    assert not hasattr(nodes, "CRITIC_IMPLEMENTED")
    assert not hasattr(nodes, "OVERCLAIM_LLM_IMPLEMENTED")
    assert not hasattr(nodes, "OVERCLAIM_LLM_PENDING_WARNING")


@pytest.mark.parametrize("revisions", [0, MAX_REVISIONS - 1, MAX_REVISIONS])
def test_critic_node_increments_only_with_revisions_left(revisions: int) -> None:
    design = f.design(config=f.mia_config(baselines=["dcr_diff"]), estimate=f.estimate())
    out = nodes.critic_node(
        f.planner_state(design=design, revisions=revisions),
        CriticDeps(SETTINGS, pf.critic_llm_deps()[0], NullSink(), prompts=pf.PROMPTS),
    )
    assert out["critic"].revision == revisions
    if revisions < MAX_REVISIONS:
        assert out["revisions"] == revisions + 1
    else:
        assert "revisions" not in out


def test_surviving_dimension_conflict_is_a_warning_and_never_blocks() -> None:
    a = f.assessment(judgement=f.novelty_out(uncovered_dimension="none"))  # partially_done
    design = f.design(config=f.mia_config(), estimate=f.estimate())
    out = nodes.critic_node(
        f.planner_state(design=design, assessment=a),
        CriticDeps(SETTINGS, pf.critic_llm_deps()[0], NullSink(), prompts=pf.PROMPTS),
    )
    j1 = [x for x in out["critic"].findings if x.message.startswith("J1:")]
    assert [(x.severity, x.target) for x in j1] == [("warning", "assessment")]
    assert "revisions" not in out
    assert not any(
        x.message.startswith("J1:") for x in out["critic"].findings if x.severity == "blocker"
    )
