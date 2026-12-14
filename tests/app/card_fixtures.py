"""Shared builders for the Experiment Card tests (offline)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from contract_factories import (
    assessment,
    backdoor_config,
    critic_finding,
    critic_report,
    design,
    estimate,
    gate2_request,
    novelty_out,
)

from mlsec_planner.contracts import (
    CheckName,
    Gate2Request,
    MIAGenLRAConfig,
    Verdict,
)

EXAMPLE = Path(__file__).resolve().parents[2] / "configs" / "examples" / "mia_tvae_cpu.yaml"


def example_config() -> MIAGenLRAConfig:
    return MIAGenLRAConfig.model_validate(yaml.safe_load(EXAMPLE.read_text()))


def finding(check: CheckName, row_id: str, severity: str = "warning", **over: Any):
    return critic_finding(
        check=check,
        severity=severity,
        message=f"{row_id}: something to look at",
        **over,
    )


def t1_finding():
    return finding(CheckName.TEMPLATE_RUNNABLE, "T1", ref="template")


def mia_request(findings: list | None = None, **over: Any) -> Gate2Request:
    """Request from the example config; the critic reports T1 as it does for every MIA card."""
    fs = [t1_finding()] if findings is None else findings
    data: dict[str, Any] = {
        "design": design(config=example_config(), estimate=None),
        "critic": critic_report(findings=fs, overclaim_status="ok"),
    }
    return gate2_request(**(data | over))


def prose_request(**over: Any) -> Gate2Request:
    d = design(topic=None, template=None, config=None, estimate=None)
    return gate2_request(design=d, critic=critic_report(findings=[]), **over)


def stub_request(**over: Any) -> Gate2Request:
    d = design(
        topic="backdoors_hidden_objectives",
        template="backdoor_poisoning",
        config=backdoor_config(),
        estimate=None,
    )
    return gate2_request(design=d, critic=critic_report(findings=[t1_finding()]), **over)


def already_done_assessment():
    return assessment(
        judgement=novelty_out(verdict=Verdict.ALREADY_DONE, uncovered_dimension="none")
    )


__all__ = [
    "already_done_assessment",
    "estimate",
    "example_config",
    "finding",
    "mia_request",
    "prose_request",
    "stub_request",
    "t1_finding",
]
