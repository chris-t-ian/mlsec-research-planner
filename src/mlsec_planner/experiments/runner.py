"""Run a validated config: every seed through the template's hand-written function.

Only registered, hand-written template code runs. The runner contains no experiment logic:
no splits, scoring or aggregation (Chris-owned).
"""

from __future__ import annotations

import json
import logging
import math
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from mlsec_planner.config import PROJECT_ROOT
from mlsec_planner.contracts import ExperimentConfig
from mlsec_planner.experiments.backdoor_poisoning import run_backdoor_poisoning
from mlsec_planner.experiments.mia_gen_lra import run_mia_gen_lra
from mlsec_planner.experiments.sae_feature_suppression import run_sae_feature_suppression

logger = logging.getLogger(__name__)
# Exception text and tracebacks go only here: propagate=False keeps them off the root
# handlers (stderr); run() attaches the per-run file handler for the duration of a run.
detail_logger = logging.getLogger("mlsec_planner.experiments.run_log")
detail_logger.propagate = False
_PKG_LOGGER = "mlsec_planner.experiments"
RUN_LOG = "run.log"

TemplateFn = Callable[[Any, int], dict[str, float]]


class RunnerError(RuntimeError):
    """The run could not start or finish. Message is user-safe."""


class SeedFailedError(RunnerError):
    """One seed raised. `seed` says which; outputs written so far are on disk."""

    def __init__(self, seed: int, cause: str, log_path: Path | None = None) -> None:
        super().__init__(f"Seed {seed} failed: {cause}")
        self.seed = seed
        self.cause = cause
        self.log_path = log_path


@dataclass(frozen=True)
class RunnerDeps:
    """Template name -> callable(config, seed) -> metrics for that seed."""

    templates: dict[str, TemplateFn] = field(default_factory=dict)


def default_deps() -> RunnerDeps:
    # Stubs are registered so every template has an entry; run() still refuses
    # templates whose config class has RUNNABLE = False.
    return RunnerDeps(
        templates={
            "mia_gen_lra": run_mia_gen_lra,
            "sae_feature_suppression": run_sae_feature_suppression,
            "backdoor_poisoning": run_backdoor_poisoning,
        }
    )


def git_state(cwd: Path = PROJECT_ROOT) -> str:
    """`<commit hash> clean|dirty`, or "unknown". Never raises."""
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True, timeout=10
        )
        if head.returncode != 0 or not head.stdout.strip():
            return "unknown"
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=cwd, capture_output=True, text=True, timeout=10
        )
        if status.returncode != 0:
            return f"{head.stdout.strip()} unknown"
        return f"{head.stdout.strip()} {'dirty' if status.stdout.strip() else 'clean'}"
    except Exception:  # git missing, timeout, odd environment: never crash the run
        return "unknown"


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _write_metrics(
    out_dir: Path, status: str, per_seed: dict[int, dict[str, float]], error: str | None
) -> None:
    payload: dict[str, Any] = {
        "status": status,
        "metrics": {str(s): m for s, m in per_seed.items()},
    }
    if error is not None:
        payload["error"] = error
    _write_atomic(out_dir / "metrics.json", json.dumps(payload, indent=2, allow_nan=False) + "\n")


def _check_metrics(raw: object) -> dict[str, float]:
    if not isinstance(raw, dict):
        raise TypeError("template must return a dict of metric name -> float")
    out: dict[str, float] = {}
    for k, v in raw.items():
        if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v):
            raise ValueError(f"metric {k!r} is not a finite number")
        out[str(k)] = float(v)
    return out


def run(config: ExperimentConfig, out_dir: Path, deps: RunnerDeps | None = None) -> Path:
    """Run every seed of `config` and write `out_dir` (runs/<experiment_id>/): config.yaml,
    metrics.json (per-seed metrics keyed by seed, plus a status field), seed (JSON list),
    git_hash. Refuses an existing non-empty `out_dir`. Returns `out_dir`.

    Raises RunnerError (SeedFailedError if a seed raised; partial outputs stay on disk with
    status "failed"; on KeyboardInterrupt/SystemExit status "interrupted" and the
    exception propagates).
    """
    deps = deps or default_deps()
    if not type(config).RUNNABLE:
        raise RunnerError(f"Template {config.template!r} is not runnable yet")
    fn = deps.templates.get(config.template)
    if fn is None:
        raise RunnerError(f"No implementation registered for template {config.template!r}")
    out_dir = Path(out_dir)
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        raise RunnerError(f"Output directory exists and is not empty: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)

    handler = logging.FileHandler(out_dir / RUN_LOG, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    attached = (logging.getLogger(_PKG_LOGGER), detail_logger)
    for lg in attached:
        lg.addHandler(handler)
    try:
        return _run_seeds(config, out_dir, fn)
    finally:
        for lg in attached:
            lg.removeHandler(handler)
        handler.close()


def _run_seeds(config: ExperimentConfig, out_dir: Path, fn: TemplateFn) -> Path:
    _write_atomic(
        out_dir / "config.yaml",
        yaml.safe_dump(config.model_dump(mode="json"), sort_keys=False),
    )
    _write_atomic(out_dir / "seed", json.dumps(config.seeds) + "\n")
    _write_atomic(out_dir / "git_hash", git_state() + "\n")

    per_seed: dict[int, dict[str, float]] = {}
    for seed in config.seeds:
        logger.info("run %s: seed %d start", config.experiment_id, seed)
        try:
            per_seed[seed] = _check_metrics(fn(config, seed))
        except Exception as exc:
            # Template exception text may carry paths or data: it goes to runs/<id>/run.log
            # only (detail_logger does not propagate); stderr and metrics.json get the type.
            cause = type(exc).__name__
            logger.error("run %s: seed %d failed: %s", config.experiment_id, seed, cause)
            detail_logger.error(
                "run %s: seed %d failed: %s: %s",
                config.experiment_id,
                seed,
                cause,
                exc,
                exc_info=True,
            )
            _write_metrics(out_dir, "failed", per_seed, f"seed {seed}: {cause}")
            raise SeedFailedError(seed, cause, out_dir / RUN_LOG) from exc
        except BaseException as exc:
            # KeyboardInterrupt, SystemExit, ...: leave a status behind, then propagate.
            logger.warning(
                "run %s: seed %d interrupted (%s)", config.experiment_id, seed, type(exc).__name__
            )
            _write_metrics(out_dir, "interrupted", per_seed, f"seed {seed}: {type(exc).__name__}")
            raise
        logger.info("run %s: seed %d done", config.experiment_id, seed)
    _write_metrics(out_dir, "complete", per_seed, None)
    return out_dir
