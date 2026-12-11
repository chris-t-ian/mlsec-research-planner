"""Gate decisions, and model-wide invariants: every contract model is frozen and strict."""

from __future__ import annotations

import inspect

import pytest
from contract_factories import gate1_request, gate2_request, one_of_each, plan_out
from pydantic import BaseModel, ValidationError

from mlsec_planner import contracts
from mlsec_planner.contracts import (
    ExperimentConfigBase,
    Gate1Decision,
    Gate2Decision,
    StrictModel,
)

ABSTRACT = {StrictModel, ExperimentConfigBase}
SAMPLES = one_of_each()


def _contract_models() -> list[type[BaseModel]]:
    return [
        obj
        for _, obj in inspect.getmembers(contracts, inspect.isclass)
        if issubclass(obj, BaseModel) and obj.__module__ == contracts.__name__
    ]


# --------------------------------------------------------------------------------- gates


def test_gate1_refine_without_content_rejected() -> None:
    with pytest.raises(ValidationError, match="refine needs refined_idea or edited_plan"):
        Gate1Decision(action="refine")


@pytest.mark.parametrize(
    "kwargs",
    [{"refined_idea": "Focus on CTGAN instead."}, {"edited_plan": plan_out()}],
    ids=["refined-idea", "edited-plan"],
)
def test_gate1_refine_with_content(kwargs: dict[str, object]) -> None:
    assert Gate1Decision(action="refine", **kwargs).action == "refine"


def test_gate1_request_error_defaults_to_none() -> None:
    assert gate1_request().error is None


def test_gate1_request_error_max_length() -> None:
    assert gate1_request(error="x" * 500).error == "x" * 500
    with pytest.raises(ValidationError, match="at most 500 characters"):
        gate1_request(error="x" * 501)


def test_gate2_request_error_defaults_to_none() -> None:
    assert gate2_request().error is None


def test_gate2_request_error_max_length() -> None:
    assert gate2_request(error="x" * 500).error == "x" * 500
    with pytest.raises(ValidationError, match="at most 500 characters"):
        gate2_request(error="x" * 501)


def test_gate2_revise_without_feedback_rejected() -> None:
    with pytest.raises(ValidationError, match="revise needs feedback"):
        Gate2Decision(action="revise")
    with pytest.raises(ValidationError, match="revise needs feedback"):
        Gate2Decision(action="revise", feedback="")


def test_gate2_revise_with_feedback() -> None:
    assert Gate2Decision(action="revise", feedback="Add a CTGAN arm.").feedback


# ------------------------------------------------------------------------ all models strict


def test_every_concrete_model_has_a_sample() -> None:
    missing = {m.__name__ for m in _contract_models()} - {c.__name__ for c in [*SAMPLES, *ABSTRACT]}
    assert not missing, f"add a sample to contract_factories.one_of_each(): {sorted(missing)}"


@pytest.mark.parametrize("model", _contract_models(), ids=lambda m: m.__name__)
def test_model_config_frozen_and_forbids_extra(model: type[BaseModel]) -> None:
    assert model.model_config.get("frozen") is True
    assert model.model_config.get("extra") == "forbid"


@pytest.mark.parametrize("instance", list(SAMPLES.values()), ids=lambda i: type(i).__name__)
def test_assignment_raises(instance: BaseModel) -> None:
    field = next(iter(type(instance).model_fields))
    with pytest.raises(ValidationError, match="frozen"):
        setattr(instance, field, getattr(instance, field))


@pytest.mark.parametrize("instance", list(SAMPLES.values()), ids=lambda i: type(i).__name__)
def test_extra_field_rejected(instance: BaseModel) -> None:
    data = instance.model_dump()
    type(instance).model_validate(data)  # the dump itself is valid
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        type(instance).model_validate({**data, "unexpected": 1})


def test_contracts_version_matches_latest_changelog_entry() -> None:
    import re

    import mlsec_planner.contracts as c

    versions = re.findall(r"^v(\d+\.\d+\.\d+):", c.__doc__ or "", flags=re.MULTILINE)
    assert versions, "module docstring has no changelog"
    assert versions[-1] == c.CONTRACTS_VERSION
