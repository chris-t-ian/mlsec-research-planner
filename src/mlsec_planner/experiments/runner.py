"""Run a validated config (skeleton)."""

from __future__ import annotations

from pathlib import Path

from mlsec_planner.contracts import ExperimentConfig


def run(config: ExperimentConfig, out_dir: Path) -> Path:
    """Run every seed of `config` with its template's hand-written implementation and write
    `out_dir` (runs/<experiment_id>/): config.yaml, metrics.json, the seeds and the git
    commit hash. Refuses an existing non-empty `out_dir`. Returns `out_dir`.
    """
    raise NotImplementedError
