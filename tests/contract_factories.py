"""Valid contract objects for tests. Paper ids use the `local:` scheme on purpose: no test
fixture should look like a real arXiv id or DOI.

Builders take keyword overrides; `*_data` functions return plain dicts for rejection tests.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from mlsec_planner.contracts import (
    BackdoorPoisoningConfig,
    CheckName,
    ClosestWorkOut,
    ComputeEstimate,
    CriticFinding,
    CriticReport,
    DesignOut,
    ExperimentDesign,
    Gate1Decision,
    Gate1Request,
    Gate2Decision,
    Gate2Request,
    JudgeContext,
    LiteratureFindings,
    LLMCall,
    MergedLiterature,
    MIAGenLRAConfig,
    NoveltyAssessment,
    NoveltyOut,
    OverclaimItemOut,
    OverclaimOut,
    PaperRef,
    Passage,
    PlanOut,
    QuoteOut,
    ResearchPlan,
    ResearchReport,
    RunStatus,
    SAEFeatureSuppressionConfig,
    SearchRequest,
    SearchResponse,
    Source,
    SubQuestion,
    ToolError,
    Verdict,
    WorkerTask,
)

PAPER_A = "local:paper_a"
PAPER_B = "local:paper_b"
PASSAGE_A = f"{PAPER_A}#0"
PASSAGE_B = f"{PAPER_B}#abstract"
TEXT_A = (
    "We show that a membership inference attack on synthetic tabular data succeeds "
    "even when the attacker only sees the released synthetic records."
)
TEXT_B = "This abstract describes a defence based on differentially private generators."
QUOTE_A = "membership inference attack on synthetic tabular data succeeds"


def paper(paper_id: str = PAPER_A, **over: Any) -> PaperRef:
    data: dict[str, Any] = {
        "paper_id": paper_id,
        "title": f"Test paper {paper_id}",
        "authors": ["A. Author"],
        "year": 2025,
        "found_via": [Source.LOCAL_KB],
        "in_local_kb": True,
    }
    return PaperRef(**(data | over))


def passage(
    passage_id: str = PASSAGE_A, paper_id: str = PAPER_A, text: str = TEXT_A, **over: Any
) -> Passage:
    data: dict[str, Any] = {
        "passage_id": passage_id,
        "paper_id": paper_id,
        "kind": "abstract" if passage_id.endswith("#abstract") else "chunk",
        "text": text,
        "source": Source.LOCAL_KB,
        "score": 0.5,
    }
    return Passage(**(data | over))


def sub_question(qid: str = "q1") -> SubQuestion:
    return SubQuestion(
        id=qid,
        question="Has a no-box MIA on TVAE synthetic data been evaluated?",
        search_queries=["membership inference synthetic tabular data"],
        rationale="Closest prior work for the attack setting.",
    )


def plan_out(**over: Any) -> PlanOut:
    data: dict[str, Any] = {
        "restated_idea": "Evaluate a no-box membership inference attack on TVAE synthetic data.",
        "sub_questions": [sub_question("q1"), sub_question("q2")],
        "key_terms": ["membership inference", "synthetic data"],
        "topic": "membership_inference",
        "assumptions": ["Attacker has a reference sample of the population."],
    }
    return PlanOut(**(data | over))


def research_plan(**over: Any) -> ResearchPlan:
    data: dict[str, Any] = {
        "idea": "Does Gen-LRA work against TVAE trained on Adult?",
        "pivot": 0,
        "plan": plan_out(),
    }
    return ResearchPlan(**(data | over))


def tool_error(**over: Any) -> ToolError:
    data: dict[str, Any] = {
        "source": Source.SEMANTIC_SCHOLAR,
        "kind": "rate_limited",
        "retryable": True,
        "message": "429 from the shared pool",
        "query": "membership inference",
    }
    return ToolError(**(data | over))


def search_request(**over: Any) -> SearchRequest:
    return SearchRequest(**({"query": "membership inference synthetic data"} | over))


def search_response(**over: Any) -> SearchResponse:
    data: dict[str, Any] = {
        "source": Source.LOCAL_KB,
        "request": search_request(),
        "papers": [paper()],
        "passages": [passage()],
    }
    return SearchResponse(**(data | over))


def worker_task(**over: Any) -> WorkerTask:
    data: dict[str, Any] = {
        "run_id": "run-1",
        "pivot": 0,
        "round": 0,
        "sub_question": sub_question(),
        "max_tool_calls": 6,
        "budget_usd_remaining": 1.0,
    }
    return WorkerTask(**(data | over))


def findings(**over: Any) -> LiteratureFindings:
    data: dict[str, Any] = {
        "pivot": 0,
        "round": 0,
        "sub_question_id": "q1",
        "papers": [paper()],
        "passages": [passage()],
        "queries_run": [(Source.LOCAL_KB, "membership inference synthetic data")],
        "sources_ok": [Source.LOCAL_KB],
    }
    return LiteratureFindings(**(data | over))


def merged(**over: Any) -> MergedLiterature:
    data: dict[str, Any] = {
        "pivot": 0,
        "rounds": 1,
        "papers": [paper(PAPER_A), paper(PAPER_B)],
        "passages": [passage(), passage(PASSAGE_B, PAPER_B, TEXT_B)],
        "sources_ok": [Source.LOCAL_KB],
        "sources_failed": [],
        "new_papers_last_round": 2,
        "saturated": False,
    }
    return MergedLiterature(**(data | over))


def judge_context(**over: Any) -> JudgeContext:
    data: dict[str, Any] = {
        "papers": [paper(PAPER_A), paper(PAPER_B)],
        "passages": [passage(), passage(PASSAGE_B, PAPER_B, TEXT_B)],
    }
    return JudgeContext(**(data | over))


def quote(passage_id: str = PASSAGE_A, text: str = QUOTE_A) -> QuoteOut:
    return QuoteOut(passage_id=passage_id, quote=text)


def closest_work_data(**over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "paper_id": PAPER_A,
        "overlap": "Same attack on the same data type.",
        "difference": "Does not evaluate TVAE.",
        "quotes": [{"passage_id": PASSAGE_A, "quote": QUOTE_A}],
    }
    return data | over


def novelty_out_data(**over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "verdict": Verdict.PARTIALLY_DONE,
        "confidence": "medium",
        "uncovered_dimension": "target",
        "closest_work": [closest_work_data()],
        "reasoning": "The attack exists; the generator differs.",
        "open_gaps": ["TVAE not evaluated"],
    }
    return data | over


def novelty_out(**over: Any) -> NoveltyOut:
    return NoveltyOut.model_validate(novelty_out_data(**over))


def assessment(**over: Any) -> NoveltyAssessment:
    data: dict[str, Any] = {
        "pivot": 0,
        "judgement": novelty_out(),
        "confidence": "medium",
        "judge_retries": 0,
        "judged_paper_ids": [PAPER_A, PAPER_B],
        "n_papers_retrieved": 5,
        "sources_ok": [Source.LOCAL_KB, Source.ARXIV],
        "sources_failed": [],
    }
    return NoveltyAssessment(**(data | over))


def mia_config_data(**over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "experiment_id": "mia-tvae-test",
        "hypothesis": "Gen-LRA beats DCR on TVAE synthetic Adult data at FPR 0.01.",
        "seeds": [0, 1, 2, 3, 4],
        "generator": "tvae",
        "generator_epochs": 300,
        "n_members": 1000,
        "n_synthetic": 1000,
        "n_reference": 1000,
        "n_target_members": 1000,
        "n_target_nonmembers": 1000,
        "baselines": ["dcr", "dcr_diff", "domias"],
        "metrics": ["auc", "tpr_at_fpr_1e-1", "tpr_at_fpr_1e-2"],
        "secondary_metrics": ["tpr_at_fpr_0"],
    }
    return data | over


def mia_config(**over: Any) -> MIAGenLRAConfig:
    return MIAGenLRAConfig(**mia_config_data(**over))


def sae_config_data(**over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "experiment_id": "sae-test",
        "hypothesis": "A short suffix suppresses a chosen SAE feature.",
        "seeds": [0, 1, 2],
        "sae_release": "test-release",
        "layer": 6,
        "feature_ids": [1, 2],
        "suffix_tokens": 8,
        "fluency_constraint": "perplexity",
        "n_prompts": 100,
        "baselines": ["random_suffix"],
        "metrics": ["feature_activation_drop"],
    }
    return data | over


def sae_config(**over: Any) -> SAEFeatureSuppressionConfig:
    return SAEFeatureSuppressionConfig(**sae_config_data(**over))


def backdoor_config_data(**over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "experiment_id": "backdoor-test",
        "hypothesis": "A 1% patch trigger reaches high attack success on MNIST.",
        "seeds": [0, 1, 2],
        "dataset": "mnist",
        "poison_rate": 0.01,
        "trigger": "patch",
        "baselines": ["clean_model"],
        "metrics": ["clean_accuracy", "attack_success_rate"],
    }
    return data | over


def backdoor_config(**over: Any) -> BackdoorPoisoningConfig:
    return BackdoorPoisoningConfig(**backdoor_config_data(**over))


def design_out() -> DesignOut:
    return DesignOut(
        rationale="Compare Gen-LRA against distance baselines.",
        expected_outcome="Gen-LRA has higher TPR at low FPR.",
        falsified_if="Gen-LRA TPR at FPR 0.01 is within baseline noise.",
        threats_to_validity=["Single dataset"],
    )


def estimate(**over: Any) -> ComputeEstimate:
    data: dict[str, Any] = {
        "cpu_hours": 1.0,
        "gpu_hours": 0.0,
        "needs_gpu": False,
        "est_usd": 0.0,
        "runnable_locally": True,
        "basis": "test",
    }
    return ComputeEstimate(**(data | over))


def design(**over: Any) -> ExperimentDesign:
    data: dict[str, Any] = {
        "revision": 0,
        "topic": "membership_inference",
        "template": "mia_gen_lra",
        "design": design_out(),
        "config": mia_config(),
        "estimate": estimate(),
    }
    return ExperimentDesign(**(data | over))


def critic_finding(**over: Any) -> CriticFinding:
    data: dict[str, Any] = {
        "check": CheckName.SEEDS,
        "origin": "deterministic",
        "severity": "warning",
        "target": "design",
        "message": "Only the minimum number of seeds.",
    }
    return CriticFinding(**(data | over))


def critic_report(**over: Any) -> CriticReport:
    return CriticReport(**({"revision": 0, "findings": [critic_finding()]} | over))


def llm_call(**over: Any) -> LLMCall:
    data: dict[str, Any] = {
        "node": "planner",
        "model": "test/model-20260101",
        "tokens_in": 100,
        "tokens_out": 50,
        "usd": 0.001,
        "latency_s": 1.2,
    }
    return LLMCall(**(data | over))


def gate1_request(**over: Any) -> Gate1Request:
    return Gate1Request(**({"plan": research_plan(), "assessment": None, "pivots_left": 2} | over))


def gate2_request(**over: Any) -> Gate2Request:
    data: dict[str, Any] = {
        "assessment": assessment(),
        "design": design(),
        "critic": critic_report(),
        "revisions_left": 2,
    }
    return Gate2Request(**(data | over))


def research_report(**over: Any) -> ResearchReport:
    data: dict[str, Any] = {
        "run_id": "run-1",
        "status": RunStatus.COMPLETED,
        "idea": "Does Gen-LRA work against TVAE trained on Adult?",
        "plans": [research_plan()],
        "assessment": assessment(),
        "design": design(),
        "critic": critic_report(),
        "cost_usd": 0.01,
        "n_llm_calls": 3,
    }
    return ResearchReport(**(data | over))


def one_of_each() -> dict[type[BaseModel], BaseModel]:
    """A valid instance of every concrete contract model (test_model_config checks coverage)."""
    instances: list[BaseModel] = [
        judge_context().validation_ctx(),
        tool_error(),
        sub_question(),
        plan_out(),
        research_plan(),
        search_request(),
        paper(),
        passage(),
        search_response(),
        worker_task(),
        findings(),
        merged(),
        judge_context(),
        quote(),
        ClosestWorkOut.model_validate(closest_work_data()),
        novelty_out(),
        assessment(),
        gate1_request(),
        Gate1Decision(action="continue"),
        Gate2Decision(action="approve"),
        mia_config(),
        sae_config(),
        backdoor_config(),
        design_out(),
        estimate(),
        design(),
        OverclaimItemOut(claim="c", problem="p", suggested_rewrite="r"),
        OverclaimOut(items=[]),
        critic_finding(),
        critic_report(),
        gate2_request(),
        llm_call(),
        research_report(),
    ]
    return {type(i): i for i in instances}


def planner_state(**over: Any) -> dict[str, Any]:
    """A PlannerState after one full pass, with every key filled."""
    data: dict[str, Any] = {
        "run_id": "run-1",
        "idea": "Does Gen-LRA work against TVAE trained on Adult?",
        "demo_mode": True,
        "budget_usd": 1.0,
        "plans": [research_plan()],
        "pivots": 0,
        "gate1": Gate1Decision(action="continue"),
        "lit_round": 1,
        "findings": [findings()],
        "literature": merged(),
        "judge_context": judge_context(),
        "assessment": assessment(),
        "design": design(),
        "critic": critic_report(),
        "revisions": 0,
        "gate2": Gate2Decision(action="approve"),
        "llm_calls": [llm_call()],
        "errors": [],
        "status": RunStatus.RUNNING,
        "report": None,
    }
    return data | over
