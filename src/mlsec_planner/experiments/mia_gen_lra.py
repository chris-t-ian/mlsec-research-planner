"""Gen-LRA membership inference on synthetic tabular data: interface stub only.

Core owned by Chris: splits, generator training, attack scoring and metrics are written by
hand there. This module fixes only the interface the runner calls.
"""

from __future__ import annotations

from mlsec_planner.contracts import MIAGenLRAConfig


def run_mia_gen_lra(config: MIAGenLRAConfig, seed: int) -> dict[str, float]:
    """Run one seed of `config`. Returns metric name -> value for config.metrics and
    config.secondary_metrics, for Gen-LRA and each baseline. Core owned by Chris.
    """
    raise NotImplementedError(
        "Chris-owned: MIA core (splits, generator training, Gen-LRA scoring, metrics)"
    )
