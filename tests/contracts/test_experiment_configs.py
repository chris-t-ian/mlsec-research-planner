"""Experiment config schemas, template selection and ExperimentDesign consistency."""

from __future__ import annotations

import json
from typing import Any, get_args

import pytest
import yaml
from contract_factories import (
    backdoor_config,
    backdoor_config_data,
    design,
    design_out,
    estimate,
    mia_config,
    mia_config_data,
    sae_config,
    sae_config_data,
)
from pydantic import TypeAdapter, ValidationError

from mlsec_planner.contracts import (
    ADULT_N_RECORDS,
    TEMPLATES,
    TOPIC_TO_TEMPLATE,
    BackdoorPoisoningConfig,
    ExperimentConfig,
    ExperimentDesign,
    MIAGenLRAConfig,
    SAEFeatureSuppressionConfig,
    Topic,
    template_for,
)

CONFIG_ADAPTER: TypeAdapter[Any] = TypeAdapter(ExperimentConfig)

# ---------------------------------------------------------------------------- MIAGenLRAConfig


def test_mia_valid_config_passes() -> None:
    cfg = mia_config()
    assert cfg.template == "mia_gen_lra"
    assert cfg.dataset == "adult"
    assert cfg.attack == "gen_lra"
    assert cfg.k == 10


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"seeds": [0, 1]}, "at least 3"),
        ({"seeds": [0, 1, 1]}, "unique"),
        ({"seeds": [0, 1, -2]}, "non-negative"),
        ({"n_members": 500, "n_target_members": 501}, "n_target_members"),
        ({"n_target_nonmembers": 999}, "tpr_at_fpr_1e-2 needs n_target_nonmembers >= 1000"),
        ({"metrics": ["auc", "tpr_at_fpr_0"]}, "metrics"),
        ({"unknown_field": 1}, "Extra inputs are not permitted"),
    ],
    ids=[
        "too-few-seeds",
        "duplicate-seeds",
        "negative-seed",
        "targets-exceed-members",
        "fpr-1e-2-too-few-nonmembers",
        "fpr-0-as-primary-metric",
        "unknown-field",
    ],
)
def test_mia_rejects(override: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ValidationError, match=fragment):
        MIAGenLRAConfig(**mia_config_data(**override))


def test_no_template_is_runnable() -> None:
    """contracts v1.0.6: the MIA core is not implemented; every config is a validated plan."""
    assert MIAGenLRAConfig.RUNNABLE is False
    assert not any(c.RUNNABLE for c in (SAEFeatureSuppressionConfig, BackdoorPoisoningConfig))


def test_adult_record_count_matches_the_mia_docstring() -> None:
    assert ADULT_N_RECORDS == 48_842
    assert f"Adult = {ADULT_N_RECORDS:,} records" in (MIAGenLRAConfig.__doc__ or "")


def test_mia_fpr_1e_2_accepts_exactly_1000_nonmembers() -> None:
    assert mia_config(n_target_nonmembers=1000).n_target_nonmembers == 1000


def test_mia_without_fpr_1e_2_accepts_fewer_nonmembers() -> None:
    cfg = mia_config(n_target_nonmembers=500, metrics=["auc", "tpr_at_fpr_1e-1"])
    assert cfg.n_target_nonmembers == 500


# ---------------------------------------------------------------------- discriminated union


@pytest.mark.parametrize(
    ("data", "cls"),
    [
        (mia_config_data(template="mia_gen_lra"), MIAGenLRAConfig),
        (sae_config_data(template="sae_feature_suppression"), SAEFeatureSuppressionConfig),
        (backdoor_config_data(template="backdoor_poisoning"), BackdoorPoisoningConfig),
    ],
    ids=["mia", "sae", "backdoor"],
)
def test_union_picks_class_by_template(data: dict[str, Any], cls: type) -> None:
    assert type(CONFIG_ADAPTER.validate_python(data)) is cls


def test_union_rejects_unknown_template() -> None:
    with pytest.raises(ValidationError):
        CONFIG_ADAPTER.validate_python(mia_config_data(template="nope"))


def test_union_rejects_missing_template() -> None:
    with pytest.raises(ValidationError):
        CONFIG_ADAPTER.validate_python(mia_config_data())


@pytest.mark.parametrize("cfg", [mia_config(), sae_config(), backdoor_config()], ids=str)
def test_yaml_round_trip(cfg: Any) -> None:
    text = yaml.safe_dump(cfg.model_dump(mode="json"), sort_keys=False)
    loaded = CONFIG_ADAPTER.validate_python(yaml.safe_load(text))
    assert type(loaded) is type(cfg)
    assert loaded == cfg


# --------------------------------------------------------------------------- llm_json_schema


def _keys_anywhere(node: Any) -> set[str]:
    if isinstance(node, dict):
        return set(node) | {k for v in node.values() for k in _keys_anywhere(v)}
    if isinstance(node, list):
        return {k for v in node for k in _keys_anywhere(v)}
    return set()


@pytest.mark.parametrize("name", sorted(TEMPLATES))
def test_llm_json_schema(name: str) -> None:
    cls = TEMPLATES[name]
    schema = cls.llm_json_schema()
    props = schema["properties"]
    assert cls.FIXED_FIELDS
    assert not cls.FIXED_FIELDS & set(props)
    assert "template" not in props
    assert schema["required"] == list(props)
    assert schema["additionalProperties"] is False
    assert "default" not in _keys_anywhere(schema)
    assert json.loads(json.dumps(schema)) == schema


def test_llm_json_schema_does_not_mutate_model_schema() -> None:
    MIAGenLRAConfig.llm_json_schema()
    assert "template" in MIAGenLRAConfig.model_json_schema()["properties"]


# ----------------------------------------------------------------------- template selection


@pytest.mark.parametrize(("topic", "template"), sorted(TOPIC_TO_TEMPLATE.items()))
def test_template_for_mapped_topics(topic: Topic, template: str) -> None:
    assert template_for(topic) == template
    assert template in TEMPLATES


def test_template_for_unmapped() -> None:
    assert template_for("other") is None
    assert template_for(None) is None


def test_topic_map_keys_are_topics() -> None:
    assert set(TOPIC_TO_TEMPLATE) <= set(get_args(Topic))


# ------------------------------------------------------------------------- ExperimentDesign


def test_design_valid_with_config_and_estimate() -> None:
    d = design()
    assert isinstance(d.config, MIAGenLRAConfig)


def test_design_valid_prose_only() -> None:
    d = ExperimentDesign(revision=0, topic="other", template=None, design=design_out())
    assert d.config is None


def test_design_config_from_dict_uses_discriminator() -> None:
    d = ExperimentDesign.model_validate(
        {
            "revision": 0,
            "topic": "membership_inference",
            "template": "mia_gen_lra",
            "design": design_out().model_dump(),
            "config": mia_config_data(template="mia_gen_lra"),
        }
    )
    assert isinstance(d.config, MIAGenLRAConfig)


def test_design_rejects_wrong_template_for_topic() -> None:
    with pytest.raises(ValidationError, match="template must be 'mia_gen_lra'"):
        design(template="backdoor_poisoning", config=backdoor_config(), estimate=None)


def test_design_rejects_template_without_config() -> None:
    with pytest.raises(ValidationError, match="config must be present iff a template exists"):
        design(config=None, estimate=None)


def test_design_rejects_config_without_template() -> None:
    with pytest.raises(ValidationError, match="config must be present iff a template exists"):
        design(topic="other", template=None)


def test_design_rejects_estimate_without_config() -> None:
    with pytest.raises(ValidationError, match="no estimate without a config"):
        design(topic="other", template=None, config=None, estimate=estimate())


def test_design_rejects_config_of_other_template() -> None:
    with pytest.raises(ValidationError, match=r"config\.template differs"):
        design(config=sae_config())
