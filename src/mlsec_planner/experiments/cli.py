"""Command line entry point behind the repo-root run.py."""

from __future__ import annotations

import argparse
from pathlib import Path

from mlsec_planner.config import PROJECT_ROOT
from mlsec_planner.experiments.loader import load_config
from mlsec_planner.experiments.runner import run

RUNS_DIR = PROJECT_ROOT / "runs"


def main(argv: list[str] | None = None) -> int:
    """`python run.py --config configs/<id>.yaml`: validate, then run into runs/<id>/."""
    parser = argparse.ArgumentParser(description="Run a validated experiment config.")
    parser.add_argument("--config", type=Path, required=True, help="configs/<id>.yaml")
    args = parser.parse_args(argv)
    config = load_config(args.config)
    run(config, RUNS_DIR / config.experiment_id)
    return 0
