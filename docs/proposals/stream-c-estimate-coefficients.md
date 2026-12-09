# Proposal: defaults for EstimateCoefficients

Status: proposal. Every number below is **to be measured by Chris**; none is measured yet and
none is committed anywhere in code. `compute_estimate(config, coeffs)` takes the values as an
injected `EstimateCoefficients` without defaults.

## Formula (implemented, MIA template)

    fit_s     = generator_epochs * (n_members / 1000) * sec_per_epoch_per_1k_rows[generator]
    attack_s  = (n_target_members + n_target_nonmembers) * attack_sec_per_target
    cpu_hours = len(seeds) * (fit_s + attack_s) / 3600
    runnable_locally = cpu_hours <= cpu_hours_limit_local

Assumes linear cost in rows and epochs, which is itself to be checked by the timing runs.
SAE and backdoor templates return 0 with an explicit "not estimated" warning.

## Coefficients and how to obtain them

| Field | Value | Source |
|---|---|---|
| tvae_sec_per_epoch_per_1k_rows | to be measured by Chris | time one TVAE fit at T=1000 and T=39k on the 2017 Mac (TODO in MIAGenLRAConfig docstring), divide by epochs and T/1000 |
| ctgan_sec_per_epoch_per_1k_rows | to be measured by Chris | same for CTGAN |
| attack_sec_per_target | to be measured by Chris | time Gen-LRA plus the three baselines on one seed, divide by 2000 targets |
| gpu_usd_per_hour | to be measured by Chris | price of the GPU instance actually chosen; unused until a GPU template runs |
| cpu_hours_limit_local | to be measured by Chris | Chris decides how long a run may occupy the Mac |
| cpu_regime_max_members | to be measured by Chris | where the fit time stops being acceptable; contract text says the CPU regime is around 1000 |

Check the linearity assumption with at least two sizes (T=1000 and T=39k) before trusting
extrapolation.
