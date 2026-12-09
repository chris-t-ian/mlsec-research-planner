"""configs/examples: one per template, 5 seeds each, schema-valid."""

from __future__ import annotations

import pytest

from mlsec_planner.config import PROJECT_ROOT
from mlsec_planner.contracts import TEMPLATES
from mlsec_planner.experiments.loader import ExperimentConfigError, load_config, validate_config

EXAMPLES = sorted((PROJECT_ROOT / "configs" / "examples").glob("*.yaml"))


def test_examples_found() -> None:
    assert len(EXAMPLES) >= 4


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_example_valid_with_five_seeds(path) -> None:  # type: ignore[no-untyped-def]
    cfg = validate_config(path)
    assert len(cfg.seeds) == 5
    if type(cfg).RUNNABLE:
        assert load_config(path) == cfg
    else:
        with pytest.raises(ExperimentConfigError, match="not runnable"):
            load_config(path)


def test_one_example_per_template() -> None:
    seen = [validate_config(p).template for p in EXAMPLES]
    assert set(seen) == set(TEMPLATES)
    assert len(seen) == len(set(seen)) + 1  # the two MIA examples
