"""Compute estimate for a config (skeleton). Never filled by the LLM."""

from __future__ import annotations

from mlsec_planner.contracts import ComputeEstimate, ExperimentConfig


def compute_estimate(config: ExperimentConfig) -> ComputeEstimate:
    """Deterministic CPU/GPU hours and cost for `config`, with `basis` explaining the
    numbers and `warnings` for sizes beyond the CPU regime of the development machine.
    """
    raise NotImplementedError
