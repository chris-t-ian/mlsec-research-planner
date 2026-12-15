"""Facts about the design phase of a finished run, read from the final PlannerState.

Used by the scripts (e2e, bake-off, eval runner) so they report the same fields. Pure: no I/O,
no LLM call."""

from pydantic import BaseModel

from mlsec_planner.contracts import CheckName, PlannerState


class DesignSummary(BaseModel):
    design_status: str  # "designed" | "not_designed" (no design in the final state)
    template: str | None = None
    # None: no config (no design, or a prose-only design); else the config re-validates
    config_valid: bool | None = None
    critic_checks: dict[str, str] = {}  # per check: "ok" | "warning" | "blocker"; {} = no critic
    overclaim_status: str | None = None
    overclaim_findings: int = 0
    revisions: int = 0  # Gate 2 "revise" rounds used
    gate2_reached: bool = False  # a Gate 2 decision is in the state


def design_summary(state: PlannerState) -> DesignSummary:
    design = state.get("design")
    critic = state.get("critic")
    config_valid: bool | None = None
    if design is not None and design.config is not None:
        try:
            type(design.config).model_validate(design.config.model_dump())
            config_valid = True
        except ValueError:
            config_valid = False
    checks: dict[str, str] = {}
    if critic is not None:
        for name in CheckName:
            severities = {f.severity for f in critic.findings if f.check == name}
            checks[name.value] = (
                "blocker" if "blocker" in severities else "warning" if severities else "ok"
            )
    return DesignSummary(
        design_status="designed" if design is not None else "not_designed",
        template=design.template if design is not None else None,
        config_valid=config_valid,
        critic_checks=checks,
        overclaim_status=critic.overclaim_status if critic is not None else None,
        overclaim_findings=(
            sum(f.origin == "llm" for f in critic.findings) if critic is not None else 0
        ),
        revisions=state.get("revisions", 0),
        gate2_reached=state.get("gate2") is not None,
    )
