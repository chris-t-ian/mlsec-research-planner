"""Runner and CLI plumbing with fake templates (no training)."""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path

import contract_factories as f
import pytest
import yaml

from mlsec_planner import config as config_mod
from mlsec_planner.config import PROJECT_ROOT
from mlsec_planner.contracts import MIAGenLRAConfig
from mlsec_planner.experiments import runner as runner_mod
from mlsec_planner.experiments.cli import main
from mlsec_planner.experiments.loader import load_config, validate_config
from mlsec_planner.experiments.runner import (
    RunnerDeps,
    RunnerError,
    SeedFailedError,
    git_state,
    run,
)

CPU = PROJECT_ROOT / "configs" / "examples" / "mia_tvae_cpu.yaml"


def _fake(config: object, seed: int) -> dict[str, float]:
    return {"auc": 0.5 + seed / 100, "tpr_at_fpr_1e-2": 0.01}


DEPS = RunnerDeps(templates={"mia_gen_lra": _fake})


@pytest.fixture
def runnable_mia(monkeypatch: pytest.MonkeyPatch) -> None:
    """No template is runnable since contracts v1.0.6. The run path stays tested as plumbing
    by treating the MIA config as runnable for these tests only."""
    monkeypatch.setattr(MIAGenLRAConfig, "RUNNABLE", True)


@pytest.mark.usefixtures("runnable_mia")
def test_cli_writes_run_files(tmp_path: Path) -> None:
    code = main(["--config", str(CPU)], deps=DEPS, runs_dir=tmp_path)
    assert code == 0
    out = tmp_path / "mia-tvae-cpu"
    assert sorted(p.name for p in out.iterdir()) == [
        "config.yaml",
        "git_hash",
        "metrics.json",
        "run.log",
        "seed",
    ]
    metrics = json.loads((out / "metrics.json").read_text())
    assert metrics["status"] == "complete"
    assert list(metrics["metrics"]) == ["0", "1", "2", "3", "4"]
    assert metrics["metrics"]["3"]["auc"] == 0.53
    assert json.loads((out / "seed").read_text()) == [0, 1, 2, 3, 4]
    assert (out / "git_hash").read_text().strip()
    # config.yaml round-trips
    assert load_config(out / "config.yaml") == load_config(CPU)


@pytest.mark.usefixtures("runnable_mia")
def test_refuses_non_empty_dir(tmp_path: Path) -> None:
    (tmp_path / "x").write_text("keep")
    with pytest.raises(RunnerError, match="not empty"):
        run(f.mia_config(), tmp_path, DEPS)
    assert (tmp_path / "x").read_text() == "keep"


@pytest.mark.usefixtures("runnable_mia")
def test_accepts_existing_empty_dir(tmp_path: Path) -> None:
    run(f.mia_config(), tmp_path, DEPS)
    assert (tmp_path / "metrics.json").exists()


@pytest.mark.usefixtures("runnable_mia")
def test_cli_existing_dir_is_friendly(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--config", str(CPU)], deps=DEPS, runs_dir=tmp_path) == 0
    assert main(["--config", str(CPU)], deps=DEPS, runs_dir=tmp_path) == 1
    err = capsys.readouterr().err
    assert "not empty" in err and "Traceback" not in err


@pytest.mark.usefixtures("runnable_mia")
def test_seed_failure_writes_partial_and_reraises(
    tmp_path: Path,
) -> None:
    def flaky(config: object, seed: int) -> dict[str, float]:
        if seed == 2:
            raise RuntimeError("boom")
        return {"auc": 0.6}

    with pytest.raises(SeedFailedError) as ei:
        run(f.mia_config(), tmp_path / "r", RunnerDeps(templates={"mia_gen_lra": flaky}))
    assert ei.value.seed == 2
    metrics = json.loads((tmp_path / "r" / "metrics.json").read_text())
    assert metrics["status"] == "failed"
    assert list(metrics["metrics"]) == ["0", "1"]
    assert metrics["error"] == "seed 2: RuntimeError"
    assert "boom" not in json.dumps(metrics) and "boom" not in str(ei.value)
    assert "boom" in (tmp_path / "r" / "run.log").read_text()  # details only in run.log
    assert not list((tmp_path / "r").glob("*.tmp"))


@pytest.mark.usefixtures("runnable_mia")
def test_interrupt_writes_status_and_reraises(tmp_path: Path) -> None:
    def interrupted(config: object, seed: int) -> dict[str, float]:
        if seed == 1:
            raise KeyboardInterrupt
        return {"auc": 0.6}

    with pytest.raises(KeyboardInterrupt):
        run(f.mia_config(), tmp_path / "r", RunnerDeps(templates={"mia_gen_lra": interrupted}))
    metrics = json.loads((tmp_path / "r" / "metrics.json").read_text())
    assert metrics["status"] == "interrupted"
    assert list(metrics["metrics"]) == ["0"]
    assert "seed 1" in metrics["error"]


@pytest.mark.usefixtures("runnable_mia")
@pytest.mark.parametrize("bad", [float("nan"), "x", None])
def test_bad_metric_values_fail_the_seed(tmp_path: Path, bad: object) -> None:
    def fn(config: object, seed: int) -> dict[str, float]:
        return {"auc": bad}  # type: ignore[dict-item]

    with pytest.raises(SeedFailedError):
        run(f.mia_config(), tmp_path / "r", RunnerDeps(templates={"mia_gen_lra": fn}))
    assert json.loads((tmp_path / "r" / "metrics.json").read_text())["status"] == "failed"


def test_not_runnable_and_unregistered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RunnerError, match="not runnable"):
        run(f.sae_config(), tmp_path / "a", DEPS)
    with pytest.raises(RunnerError, match="not runnable"):
        run(f.mia_config(), tmp_path / "c", DEPS)  # contracts v1.0.6
    monkeypatch.setattr(MIAGenLRAConfig, "RUNNABLE", True)
    with pytest.raises(RunnerError, match="No implementation"):
        run(f.mia_config(), tmp_path / "b", RunnerDeps())
    assert not any((tmp_path / n).exists() for n in ("a", "b", "c"))


def test_git_state_unknown_never_crashes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **k: object) -> None:
        raise FileNotFoundError("git")

    monkeypatch.setattr(runner_mod.subprocess, "run", boom)
    assert git_state(tmp_path) == "unknown"


def test_git_state_format() -> None:
    value = git_state()
    assert value == "unknown" or value.split()[1] in {"clean", "dirty", "unknown"}


def test_default_cli_refuses_mia_as_not_runnable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """contracts v1.0.6: the real default CLI stops before any seed runs."""
    assert validate_config(CPU)  # the plan itself is valid
    assert main(["--config", str(CPU)], runs_dir=tmp_path) == 1
    err = capsys.readouterr().err
    assert "not runnable" in err and "Seed 0" not in err and "Traceback" not in err
    assert not any(tmp_path.iterdir())


@pytest.mark.usefixtures("runnable_mia")
def test_default_cli_reports_chris_owned_stub(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--config", str(CPU)], runs_dir=tmp_path) == 1
    err = capsys.readouterr().err
    assert "NotImplementedError" in err and "Seed 0" in err


def test_cli_missing_and_stub_configs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--config", str(tmp_path / "no.yaml")], runs_dir=tmp_path) == 1
    p = tmp_path / "sae.yaml"
    p.write_text(yaml.safe_dump({"template": "sae_feature_suppression"} | f.sae_config_data()))
    assert main(["--config", str(p)], runs_dir=tmp_path) == 1
    assert "not runnable" in capsys.readouterr().err


def test_run_py_entry_missing_config(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Execute run.py's __main__ path in-process (no subprocess, no network)."""
    argv = ["run.py", "--config", str(tmp_path / "no.yaml")]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sys, "argv", argv)
        mp.setattr(config_mod, "configure_logging", lambda *a, **k: None)  # global state
        with pytest.raises(SystemExit) as ei:
            runpy.run_path(str(PROJECT_ROOT / "run.py"), run_name="__main__")
    assert ei.value.code == 1
    err = capsys.readouterr().err
    assert "error:" in err and "Traceback" not in err


@pytest.fixture
def real_logging():
    import logging

    root = logging.getLogger()
    level, handlers = root.level, list(root.handlers)
    yield
    root.setLevel(level)
    root.handlers[:] = handlers


def _failing(config: object, seed: int) -> dict[str, float]:
    if seed == 2:
        raise RuntimeError("secret-value-123")
    return {"auc": 0.6}


@pytest.mark.usefixtures("runnable_mia")
def test_seed_failure_stderr_friendly_details_in_run_log(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], real_logging: None
) -> None:
    import logging

    config_mod.configure_logging("INFO")
    root = logging.getLogger()
    # pytest's capture handlers sit on root; add a stderr handler like basicConfig would.
    stream = logging.StreamHandler(sys.stderr)
    root.addHandler(stream)
    try:
        deps = RunnerDeps(templates={"mia_gen_lra": _failing})
        assert main(["--config", str(CPU)], deps=deps, runs_dir=tmp_path) == 1
    finally:
        root.removeHandler(stream)
    err = capfd.readouterr().err
    log_path = tmp_path / load_config(CPU).experiment_id / "run.log"
    assert "Seed 2" in err and "RuntimeError" in err and str(log_path) in err
    assert "secret-value-123" not in err and "Traceback" not in err
    text = log_path.read_text()
    assert "secret-value-123" in text and "Traceback" in text


@pytest.mark.usefixtures("runnable_mia")
def test_no_handler_left_after_run(tmp_path: Path) -> None:
    import logging

    names = ["mlsec_planner.experiments", runner_mod.detail_logger.name, ""]
    before = [len(logging.getLogger(n).handlers) for n in names]
    run(f.mia_config(), tmp_path / "ok", RunnerDeps(templates={"mia_gen_lra": _fake}))
    with pytest.raises(SeedFailedError):
        run(f.mia_config(), tmp_path / "bad", RunnerDeps(templates={"mia_gen_lra": _failing}))
    assert [len(logging.getLogger(n).handlers) for n in names] == before
