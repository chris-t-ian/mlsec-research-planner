"""models.prices in config/settings.yaml: typed, and complete for every configured model."""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from mlsec_planner.config import SETTINGS_YAML, ModelPrice, ModelsConfig, Settings


def _raw_models() -> dict[str, Any]:
    return yaml.safe_load(SETTINGS_YAML.read_text(encoding="utf-8"))["models"]


def test_every_configured_model_has_a_price() -> None:
    models = Settings(_env_file=None).models  # type: ignore[call-arg]
    assert models.configured_ids()
    for model in models.configured_ids():
        assert isinstance(models.price_for(model), ModelPrice)


def test_prices_load_as_given_in_yaml() -> None:
    models = Settings(_env_file=None).models  # type: ignore[call-arg]
    assert {k: v.model_dump() for k, v in models.prices.items()} == _raw_models()["prices"]


def test_missing_price_fails_at_startup() -> None:
    raw = _raw_models()
    raw["prices"].pop(raw["judge"])
    with pytest.raises(ValidationError, match="no entry for"):
        ModelsConfig(**raw)


def test_critic_model_needs_a_price_too() -> None:
    raw = _raw_models() | {"critic": "google/unpriced-critic-20260101"}
    with pytest.raises(ValidationError, match="unpriced-critic"):
        ModelsConfig(**raw)


def test_critic_is_required() -> None:
    raw = _raw_models()
    raw.pop("critic")
    with pytest.raises(ValidationError, match="critic"):
        ModelsConfig(**raw)


def test_selectable_models_need_a_price_too() -> None:
    raw = _raw_models() | {"selectable": ["some/other-model-20260101"]}
    with pytest.raises(ValidationError, match="some/other-model-20260101"):
        ModelsConfig(**raw)


@pytest.mark.parametrize(
    "bad",
    [
        {"usd_per_1m_in": -0.1, "usd_per_1m_out": 0.1},
        {"usd_per_1m_in": 0.1},
        {"usd_per_1m_in": 0.1, "usd_per_1m_out": 0.1, "usd_per_token": 0.1},
    ],
)
def test_price_entries_are_typed(bad: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        ModelPrice(**bad)


def test_price_for_unknown_model() -> None:
    with pytest.raises(KeyError):
        Settings(_env_file=None).models.price_for("unknown/model-20260101")  # type: ignore[call-arg]
