"""Load and validate an experiment config file."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import TypeAdapter, ValidationError

from mlsec_planner.contracts import ExperimentConfig

_ADAPTER: TypeAdapter[Any] = TypeAdapter(ExperimentConfig)


class ExperimentConfigError(ValueError):
    """The config file is missing, invalid, or its template is not runnable. User-safe."""


def _describe(exc: ValidationError) -> str:
    """Field names and short rule names only: never the offending input values."""
    parts = []
    for err in exc.errors(include_input=False, include_url=False):
        loc = ".".join(str(x) for x in err["loc"]) or "<root>"
        parts.append(f"{loc}: {err['type']}")
    return "; ".join(parts)


def validate_config(path: Path) -> ExperimentConfig:
    """Read YAML from `path` (safe_load) and validate it as contracts.ExperimentConfig,
    discriminated on `template`. Does not check RUNNABLE, so stub templates can be
    schema-tested.

    Raises ExperimentConfigError.
    """
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ExperimentConfigError(f"Config file not found: {path}") from None
    except (OSError, UnicodeDecodeError):
        raise ExperimentConfigError(f"Config file cannot be read: {path}") from None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        raise ExperimentConfigError(f"Config file is not valid YAML: {path}") from None
    if not isinstance(data, dict):
        raise ExperimentConfigError(f"Config file must contain a YAML mapping: {path}")
    try:
        return _ADAPTER.validate_python(data)
    except ValidationError as exc:
        raise ExperimentConfigError(f"Invalid config {path} ({_describe(exc)})") from None


def load_config(path: Path) -> ExperimentConfig:
    """`validate_config` plus a refusal of templates whose class has RUNNABLE = False.

    Raises ExperimentConfigError.
    """
    config = validate_config(path)
    if not type(config).RUNNABLE:
        raise ExperimentConfigError(f"Template {config.template!r} is not runnable yet")
    return config
