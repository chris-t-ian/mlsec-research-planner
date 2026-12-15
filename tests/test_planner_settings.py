"""The `planner:` section of config/settings.yaml loads into typed, bounded settings."""

from __future__ import annotations

import pytest
import yaml
from pydantic import ValidationError

from mlsec_planner.config import SETTINGS_YAML, PlannerConfig, Settings

EXPECTED_KEYS = {
    "run_budget_usd",
    "max_lit_rounds",
    "saturation_min_new_papers",
    "worker_max_tool_calls",
    "judge_max_papers",
    "judge_max_passages_per_paper",
    "judge_paper_ranking",
    "lit_top_k",
    "use_fallback_model",
    "design_enabled",
    "targeted_search_enabled",
}


def test_settings_yaml_loads_planner_section() -> None:
    planner = Settings(_env_file=None).planner  # type: ignore[call-arg]
    assert isinstance(planner, PlannerConfig)
    assert set(PlannerConfig.model_fields) == EXPECTED_KEYS
    raw = yaml.safe_load(SETTINGS_YAML.read_text(encoding="utf-8"))["planner"]
    # targeted_search_enabled has a code default (spec 2026-12-15); settings.yaml may omit it
    assert planner.model_dump() == {"targeted_search_enabled": True} | raw


def test_planner_section_is_required() -> None:
    assert Settings.model_fields["planner"].is_required()


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("run_budget_usd", 0),
        ("run_budget_usd", 1.01),
        ("max_lit_rounds", 0),
        ("saturation_min_new_papers", -1),
        ("worker_max_tool_calls", 13),
        ("judge_max_papers", 0),
        ("judge_max_passages_per_paper", 11),
        ("lit_top_k", 26),
    ],
)
def test_planner_bounds(key: str, bad: float) -> None:
    raw = yaml.safe_load(SETTINGS_YAML.read_text(encoding="utf-8"))["planner"]
    with pytest.raises(ValidationError):
        PlannerConfig(**(raw | {key: bad}))


def test_judge_paper_ranking_values() -> None:
    cfg = Settings(_env_file=None).planner  # type: ignore[call-arg]
    assert cfg.judge_paper_ranking == "score"
    assert cfg.model_copy(update={"judge_paper_ranking": "rerank"}).judge_paper_ranking == "rerank"
    with pytest.raises(ValidationError):
        PlannerConfig.model_validate({**cfg.model_dump(), "judge_paper_ranking": "x"})
