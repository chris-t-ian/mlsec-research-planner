"""Stream C skeletons and the example configs."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import contract_factories as f
import pytest
import yaml
from pydantic import TypeAdapter

from mlsec_planner.config import PROJECT_ROOT
from mlsec_planner.contracts import ExperimentConfig, MIAGenLRAConfig
from mlsec_planner.experiments.cli import main
from mlsec_planner.experiments.estimate import compute_estimate
from mlsec_planner.experiments.loader import load_config
from mlsec_planner.experiments.mia_gen_lra import run_mia_gen_lra
from mlsec_planner.experiments.runner import run

NOT_IMPLEMENTED = pytest.mark.xfail(strict=True, raises=NotImplementedError)
EXAMPLES = PROJECT_ROOT / "configs" / "examples"
CPU = EXAMPLES / "mia_tvae_cpu.yaml"
PAPER = EXAMPLES / "mia_tvae_paper.yaml"


def _validate(path: Path) -> Any:
    return TypeAdapter(ExperimentConfig).validate_python(yaml.safe_load(path.read_text()))


def test_cpu_example_validates() -> None:
    cfg = _validate(CPU)
    assert type(cfg) is MIAGenLRAConfig
    assert cfg.experiment_id == CPU.stem.replace("_", "-")
    assert cfg.n_members == 1000
    assert cfg.generator_epochs == 300
    assert len(cfg.seeds) == 5


def test_paper_example_validates() -> None:
    cfg = _validate(PAPER)
    assert type(cfg) is MIAGenLRAConfig
    assert cfg.experiment_id == PAPER.stem.replace("_", "-")
    assert (cfg.n_members, cfg.n_synthetic) == (39_000, 39_000)
    assert cfg.generator_epochs == 1000
    assert (cfg.n_target_members, cfg.n_target_nonmembers) == (1000, 1000)
    assert len(cfg.seeds) == 5


def test_run_py_help() -> None:
    result = subprocess.run(
        [sys.executable, "run.py", "--help"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "--config" in result.stdout


CALLS: dict[str, Callable[[Path], object]] = {
    "load_config": lambda p: load_config(CPU),
    "compute_estimate": lambda p: compute_estimate(f.mia_config()),
    "run": lambda p: run(f.mia_config(), p / "runs" / "mia-tvae-test"),
    "run_mia_gen_lra": lambda p: run_mia_gen_lra(f.mia_config(), seed=0),
    "cli_main": lambda p: main(["--config", str(CPU)]),
}


@NOT_IMPLEMENTED
@pytest.mark.parametrize("name", sorted(CALLS))
def test_skeleton_not_implemented(name: str, tmp_path: Path) -> None:
    CALLS[name](tmp_path)
