"""Template stubs: Chris-owned, same signature, no GPU imports."""

from __future__ import annotations

import subprocess
import sys

import contract_factories as f
import pytest

from mlsec_planner.config import PROJECT_ROOT
from mlsec_planner.contracts import TEMPLATES
from mlsec_planner.experiments.backdoor_poisoning import run_backdoor_poisoning
from mlsec_planner.experiments.runner import default_deps
from mlsec_planner.experiments.sae_feature_suppression import run_sae_feature_suppression


def test_stubs_raise_chris_owned() -> None:
    with pytest.raises(NotImplementedError, match="Chris-owned"):
        run_sae_feature_suppression(f.sae_config(), 0)
    with pytest.raises(NotImplementedError, match="Chris-owned"):
        run_backdoor_poisoning(f.backdoor_config(), 0)


def test_registry_covers_every_template() -> None:
    assert set(default_deps().templates) == set(TEMPLATES)


def test_no_gpu_modules_imported() -> None:
    code = (
        "import sys, mlsec_planner.experiments.runner as r;"
        "bad = [m for m in ('sae_lens','torch','transformer_lens') if m in sys.modules];"
        "sys.exit(1 if bad else 0)"
    )
    r = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, timeout=120)
    assert r.returncode == 0
