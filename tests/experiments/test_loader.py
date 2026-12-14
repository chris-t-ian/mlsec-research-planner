"""Config loading: validation, refusal and user-safe errors."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import contract_factories as f
import pytest
import yaml

from mlsec_planner.config import PROJECT_ROOT
from mlsec_planner.contracts import MIAGenLRAConfig
from mlsec_planner.experiments.loader import (
    ExperimentConfigError,
    load_config,
    validate_config,
)

CPU = PROJECT_ROOT / "configs" / "examples" / "mia_tvae_cpu.yaml"


def _mia() -> dict[str, object]:
    return {"template": "mia_gen_lra"} | f.mia_config_data()


def _write(tmp_path: Path, data: object) -> Path:
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(data))
    return p


def test_mia_example_validates_but_is_not_runnable() -> None:
    """contracts v1.0.6: the MIA config is a validated plan; the loader refuses to run it."""
    assert type(validate_config(CPU)) is MIAGenLRAConfig
    with pytest.raises(ExperimentConfigError, match="not runnable"):
        load_config(CPU)


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ExperimentConfigError, match="not found"):
        load_config(tmp_path / "nope.yaml")


def test_bad_yaml(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text("a: [unclosed")
    with pytest.raises(ExperimentConfigError, match="not valid YAML"):
        load_config(p)


def test_non_mapping(tmp_path: Path) -> None:
    with pytest.raises(ExperimentConfigError, match="mapping"):
        load_config(_write(tmp_path, [1, 2]))


def test_python_tags_refused(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text("a: !!python/object/apply:os.system ['true']\n")
    with pytest.raises(ExperimentConfigError):
        load_config(p)


def test_validation_error_names_fields_not_values(tmp_path: Path) -> None:
    data = _mia()
    data["n_members"] = 7_777_777
    data["hypothesis"] = "x" * 700
    with pytest.raises(ExperimentConfigError) as ei:
        load_config(_write(tmp_path, data))
    msg = str(ei.value)
    assert "n_members" in msg and "hypothesis" in msg
    assert "7777777" not in msg and "xxxx" not in msg


def test_unknown_template(tmp_path: Path) -> None:
    data = _mia()
    data["template"] = "nope"
    with pytest.raises(ExperimentConfigError):
        load_config(_write(tmp_path, data))


@pytest.mark.parametrize(
    ("template", "make"),
    [
        ("sae_feature_suppression", f.sae_config_data),
        ("backdoor_poisoning", f.backdoor_config_data),
    ],
)
def test_stub_templates_not_runnable_but_schema_valid(
    tmp_path: Path, template: str, make: Callable[[], dict[str, Any]]
) -> None:
    p = _write(tmp_path, {"template": template} | make())
    with pytest.raises(ExperimentConfigError, match="not runnable"):
        load_config(p)
    assert validate_config(p).template == template
