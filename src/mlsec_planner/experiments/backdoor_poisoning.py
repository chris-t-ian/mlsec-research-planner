"""Backdoor poisoning: interface stub only. Not runnable."""

from __future__ import annotations

from mlsec_planner.contracts import BackdoorPoisoningConfig


def run_backdoor_poisoning(config: BackdoorPoisoningConfig, seed: int) -> dict[str, float]:
    """Run one seed of `config`. Core owned by Chris."""
    raise NotImplementedError("Chris-owned: backdoor poisoning experiment")
