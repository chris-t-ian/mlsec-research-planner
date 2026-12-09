"""SAE feature suppression (GPU): interface stub only. Not runnable.

Nothing GPU-related is imported here; SAELens belongs in an optional dependency group.
"""

from __future__ import annotations

from mlsec_planner.contracts import SAEFeatureSuppressionConfig


def run_sae_feature_suppression(config: SAEFeatureSuppressionConfig, seed: int) -> dict[str, float]:
    """Run one seed of `config`. Core owned by Chris."""
    raise NotImplementedError("Chris-owned: SAE feature suppression experiment")
