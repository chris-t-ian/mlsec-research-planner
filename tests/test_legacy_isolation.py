"""The new planner packages must not load the legacy Q&A path (docs/cleanup-proposal.md)."""

from __future__ import annotations

import subprocess
import sys

LEGACY_MODULES = (
    "mlsec_planner.agent.graph",
    "mlsec_planner.agent.state",
    "mlsec_planner.tools.registry",
    "mlsec_planner.generation.answer",
    "mlsec_planner.rag_trace",
)

_PROBE = """
import sys
import mlsec_planner.agent.planner, mlsec_planner.tools.sources
import mlsec_planner.agent.planner.builder, mlsec_planner.agent.planner.checkpoint
import mlsec_planner.agent.planner.critic_checks, mlsec_planner.agent.planner.nodes
import mlsec_planner.agent.planner.llm_client
import mlsec_planner.agent.planner.routing, mlsec_planner.tools.sources.clients
import mlsec_planner.tools.sources.dedupe, mlsec_planner.experiments.cli
import mlsec_planner.experiments.mia_gen_lra, mlsec_planner.experiments.estimate
legacy = {legacy!r}
print(",".join(m for m in legacy if m in sys.modules))
"""


def test_planner_packages_do_not_import_legacy_modules() -> None:
    # A fresh interpreter: the pytest process has already imported the legacy modules.
    result = subprocess.run(
        [sys.executable, "-c", _PROBE.format(legacy=LEGACY_MODULES)],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    loaded = [m for m in result.stdout.strip().split(",") if m]
    assert not loaded, f"legacy modules loaded: {loaded}"


def test_lazy_packages_keep_public_names() -> None:
    import mlsec_planner.agent as agent
    import mlsec_planner.tools as tools

    for pkg in (agent, tools):
        assert sorted(pkg.__all__) == sorted(pkg._EXPORTS), pkg.__name__
        for name in pkg.__all__:
            assert getattr(pkg, name) is not None, f"{pkg.__name__}.{name}"
