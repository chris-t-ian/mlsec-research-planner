"""Command line entry point behind the repo-root run.py."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from mlsec_planner.config import PROJECT_ROOT
from mlsec_planner.experiments.loader import ExperimentConfigError, load_config
from mlsec_planner.experiments.runner import RunnerDeps, RunnerError, SeedFailedError, run

RUNS_DIR = PROJECT_ROOT / "runs"
logger = logging.getLogger(__name__)


def main(
    argv: list[str] | None = None,
    *,
    deps: RunnerDeps | None = None,
    runs_dir: Path | None = None,
) -> int:
    """`python run.py --config configs/<id>.yaml`: validate, then run into runs/<id>/.

    Does not configure logging (process-global state); the entry point does that.
    Returns 0 on success, 1 on a user-facing error (message on stderr, no traceback).
    """
    parser = argparse.ArgumentParser(description="Run a validated experiment config.")
    parser.add_argument("--config", type=Path, required=True, help="configs/<id>.yaml")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        run(config, (runs_dir or RUNS_DIR) / config.experiment_id, deps)
    except SeedFailedError as exc:
        where = f" Details in {exc.log_path}" if exc.log_path else ""
        sys.stderr.write(f"error: Seed {exc.seed} failed: {exc.cause}.{where}\n")
        return 1
    except (ExperimentConfigError, RunnerError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    return 0
