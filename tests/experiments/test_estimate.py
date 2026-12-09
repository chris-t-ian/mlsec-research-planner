"""compute_estimate formula structure with fake coefficients."""

from __future__ import annotations

import contract_factories as f

from mlsec_planner.experiments.estimate import EstimateCoefficients, compute_estimate

FAKE = EstimateCoefficients(
    tvae_sec_per_epoch_per_1k_rows=0.5,
    ctgan_sec_per_epoch_per_1k_rows=1.0,
    attack_sec_per_target=0.25,
    gpu_usd_per_hour=2.0,
    cpu_hours_limit_local=1.0,
    cpu_regime_max_members=2000,
)


def test_mia_formula_tvae() -> None:
    cfg = f.mia_config(generator_epochs=300, n_members=1000)  # 5 seeds, 2000 targets
    est = compute_estimate(cfg, FAKE)
    per_seed = 300 * 1 * 0.5 + 2000 * 0.25
    assert est.cpu_hours == 5 * per_seed / 3600
    assert (est.gpu_hours, est.est_usd, est.needs_gpu) == (0.0, 0.0, False)
    assert est.runnable_locally and est.warnings == []
    assert "5 seeds" in est.basis


def test_ctgan_uses_its_coefficient() -> None:
    a = compute_estimate(f.mia_config(generator="tvae"), FAKE)
    b = compute_estimate(f.mia_config(generator="ctgan"), FAKE)
    assert b.cpu_hours > a.cpu_hours


def test_large_config_warns_and_not_local() -> None:
    est = compute_estimate(f.mia_config(n_members=39_000, generator_epochs=1000), FAKE)
    assert not est.runnable_locally
    assert any("CPU regime" in w for w in est.warnings)
    assert any("local limit" in w for w in est.warnings)


def test_sae_needs_gpu_and_warns() -> None:
    est = compute_estimate(f.sae_config(), FAKE)
    assert est.needs_gpu and not est.runnable_locally
    assert any("GPU" in w for w in est.warnings)


def test_backdoor_not_runnable() -> None:
    est = compute_estimate(f.backdoor_config(), FAKE)
    assert not est.needs_gpu and not est.runnable_locally
    assert any("not runnable" in w for w in est.warnings)


def test_deterministic() -> None:
    cfg = f.mia_config()
    assert compute_estimate(cfg, FAKE) == compute_estimate(cfg, FAKE)
