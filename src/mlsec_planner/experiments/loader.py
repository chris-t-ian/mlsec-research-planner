"""Load and validate an experiment config file (skeleton)."""

from __future__ import annotations

from pathlib import Path

from mlsec_planner.contracts import ExperimentConfig


class ExperimentConfigError(ValueError):
    """The config file is missing, invalid, or its template is not runnable. User-safe."""


def load_config(path: Path) -> ExperimentConfig:
    """Read YAML from `path`, validate it as contracts.ExperimentConfig (discriminated on
    `template`) and refuse templates whose class has RUNNABLE = False.

    Raises ExperimentConfigError.
    """
    raise NotImplementedError
