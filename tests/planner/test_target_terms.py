"""Target terms: filtered against the idea text the plan was made from (search arguments
never come from retrieved text)."""

from __future__ import annotations

from typing import Any

import contract_factories as f
import planner_fakes as pf
import pytest
from pydantic import SecretStr

from mlsec_planner.agent.planner import nodes
from mlsec_planner.agent.planner.deps import PlannerDeps
from mlsec_planner.agent.planner.target_terms import filter_target_terms
from mlsec_planner.config import Settings
from mlsec_planner.contracts import Gate1Decision, RunStatus, Verdict
from mlsec_planner.events import RecordingSink

SETTINGS = Settings(_env_file=None, openrouter_api_key=SecretStr("test-key"))  # type: ignore[call-arg]
IDEA = "Does Gen-LRA work against TVAE trained on Adult?"


def test_kept_dropped_and_order() -> None:
    kept, dropped = filter_target_terms(["TVAE", "CIFAR-10", "Adult"], IDEA)
    assert kept == ["TVAE", "Adult"]
    assert dropped == ["CIFAR-10"]


@pytest.mark.parametrize(
    ("term", "idea", "ok"),
    [
        ("Adult", "trained on Adult?", True),
        ("adult", "trained on Adult?", True),
        ("Adult", "an Adulthood study", False),
        ("Adult", "a Preadult study", False),
        ("gen lra", "Gen   LRA works", True),  # whitespace collapsed
        ("ﬁne-tuning", "fine-tuning works", True),  # NFKC ligature
        ("CIFAR-10", "on CIFAR-10.", True),
    ],
)
def test_word_boundary_and_normalisation(term: str, idea: str, ok: bool) -> None:
    kept, _ = filter_target_terms([term], idea)
    assert (kept == [term]) is ok


def test_duplicates_removed() -> None:
    kept, dropped = filter_target_terms(["Adult", "adult"], IDEA)
    assert kept == ["Adult"] and dropped == []


def run(state: dict[str, Any], steps: list[Any]) -> tuple[dict[str, Any], RecordingSink]:
    llm, _ = pf.llm_deps(steps)
    sink = RecordingSink()
    update = nodes.planner_node(state, PlannerDeps(SETTINGS, llm, sink, prompts=pf.PROMPTS))  # type: ignore[arg-type]
    return update, sink


def state(**over: Any) -> dict[str, Any]:
    return {
        "run_id": "r",
        "idea": IDEA,
        "budget_usd": 1.0,
        "pivots": 0,
        "plans": [],
        "llm_calls": [],
        "status": RunStatus.RUNNING,
    } | over


def test_planner_drops_terms_not_in_idea_with_event_and_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    out = f.plan_out(target_terms=["TVAE", "Evil-Dataset"])
    with caplog.at_level("WARNING"):
        update, sink = run(state(), [pf.structured_reply(out)])
    assert update["plans"][0].plan.target_terms == ["TVAE"]
    assert "dropped 1 target term" in caplog.text
    [ev] = [
        e.data
        for e in sink.events
        if e.kind == "step_finished" and e.data["step_id"] == "planner_target_terms"
    ]
    assert ev["output"] == {"kept": ["TVAE"], "dropped": ["Evil-Dataset"]}


def test_no_event_when_all_terms_kept() -> None:
    _, sink = run(state(), [pf.structured_reply(f.plan_out(target_terms=["TVAE", "Adult"]))])
    assert not [e for e in sink.events if "planner_target_terms" in str(e.data)]


def test_pivot_plan_uses_its_own_refined_idea() -> None:
    previous = f.research_plan(idea=IDEA)
    verdict = f.assessment(
        judgement=f.novelty_out(verdict=Verdict.ALREADY_DONE, uncovered_dimension="none")
    )
    refined = "Does Gen-LRA work against CTGAN trained on Census?"
    s = state(
        pivots=1,
        plans=[previous],
        assessment=verdict.model_copy(update={"pivot": 0}),
        gate1=Gate1Decision(action="refine", refined_idea=refined),
    )
    out = f.plan_out(target_terms=["TVAE", "CTGAN", "Census"])
    update, _ = run(s, [pf.structured_reply(out)])
    assert update["plans"][0].plan.target_terms == ["CTGAN", "Census"]
