"""Compute estimate for a config. Deterministic, never filled by the LLM.

Only the formula structure lives here. Every per-unit number is an injected
`EstimateCoefficients` without defaults: they are Chris-owned and not measured yet (see
docs/proposals/stream-c-estimate-coefficients.md).
"""

from __future__ import annotations

from pydantic import Field

from mlsec_planner.contracts import (
    ComputeEstimate,
    ExperimentConfig,
    MIAGenLRAConfig,
    SAEFeatureSuppressionConfig,
    StrictModel,
)


class EstimateCoefficients(StrictModel):
    """Measured per-unit numbers. No defaults on purpose: the caller must supply measured
    values (tests pass fakes)."""

    tvae_sec_per_epoch_per_1k_rows: float = Field(ge=0)
    ctgan_sec_per_epoch_per_1k_rows: float = Field(ge=0)
    # Gen-LRA scoring plus all baselines, per target record, per seed.
    attack_sec_per_target: float = Field(ge=0)
    gpu_usd_per_hour: float = Field(ge=0)
    # runnable_locally is True iff cpu_hours <= this limit.
    cpu_hours_limit_local: float = Field(gt=0)
    # Warn when n_members exceeds this (end of the CPU regime on the development machine).
    cpu_regime_max_members: int = Field(gt=0)


def compute_estimate(config: ExperimentConfig, coeffs: EstimateCoefficients) -> ComputeEstimate:
    """Hours and cost for `config`, with `basis` explaining the numbers and `warnings` for
    sizes beyond the CPU regime and for non-runnable or GPU templates.
    """
    if isinstance(config, MIAGenLRAConfig):
        return _mia(config, coeffs)
    if isinstance(config, SAEFeatureSuppressionConfig):
        return ComputeEstimate(
            cpu_hours=0.0,
            gpu_hours=0.0,
            needs_gpu=True,
            est_usd=0.0,
            runnable_locally=False,
            basis="No estimate: sae_feature_suppression has no measured cost model.",
            warnings=[
                "Template sae_feature_suppression needs a GPU and is not runnable yet.",
                "Hours and cost are 0 because they are not estimated, not because they are free.",
            ],
        )
    return ComputeEstimate(
        cpu_hours=0.0,
        gpu_hours=0.0,
        needs_gpu=False,
        est_usd=0.0,
        runnable_locally=False,
        basis=f"No estimate: {config.template} has no measured cost model.",
        warnings=[
            f"Template {config.template} is not runnable yet.",
            "Hours and cost are 0 because they are not estimated, not because they are free.",
        ],
    )


def _mia(config: MIAGenLRAConfig, c: EstimateCoefficients) -> ComputeEstimate:
    per_epoch_1k = (
        c.tvae_sec_per_epoch_per_1k_rows
        if config.generator == "tvae"
        else c.ctgan_sec_per_epoch_per_1k_rows
    )
    fit_s = config.generator_epochs * (config.n_members / 1000) * per_epoch_1k
    n_targets = config.n_target_members + config.n_target_nonmembers
    attack_s = n_targets * c.attack_sec_per_target
    n_seeds = len(config.seeds)
    cpu_hours = n_seeds * (fit_s + attack_s) / 3600
    runnable = cpu_hours <= c.cpu_hours_limit_local
    basis = (
        f"{n_seeds} seeds x (fit + attack). fit = generator_epochs ({config.generator_epochs})"
        f" x n_members/1000 ({config.n_members / 1000:g}) x {per_epoch_1k:g} s per epoch per 1k"
        f" rows ({config.generator}) = {fit_s:.1f} s. attack = {n_targets} targets"
        f" x {c.attack_sec_per_target:g} s = {attack_s:.1f} s. Linear in rows and epochs;"
        f" CPU only, no GPU cost. Coefficients are injected, not defaults."
    )
    warnings: list[str] = []
    if config.n_members > c.cpu_regime_max_members:
        warnings.append(
            f"n_members={config.n_members} exceeds the CPU regime ({c.cpu_regime_max_members})."
        )
    if not runnable:
        warnings.append(
            f"Estimated {cpu_hours:.2f} CPU hours exceeds the local limit"
            f" of {c.cpu_hours_limit_local:g} h."
        )
    return ComputeEstimate(
        cpu_hours=cpu_hours,
        gpu_hours=0.0,
        needs_gpu=False,
        est_usd=0.0,
        runnable_locally=runnable,
        basis=basis,
        warnings=warnings,
    )
