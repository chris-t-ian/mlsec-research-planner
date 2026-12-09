"""The designer's second structured output: a template's config without its FIXED_FIELDS.

`ChatStructuredLLM.invoke_structured` takes a Pydantic class, so the LLM-facing schema is a
subclass of the template's config class that (a) advertises `TEMPLATES[t].llm_json_schema()`
(FIXED_FIELDS removed, every field required) and (b) drops FIXED_FIELDS keys from the input
before validation. Everything else is validated by the config class itself, so a bound or
cross-field violation is a parse failure and goes through the llm.py parse-retry policy
(one retry with the error named, then the call fails). `finalize_config` then builds the real
config with the fixed fields set by code.
"""

from __future__ import annotations

from functools import cache
from typing import Any

from pydantic import BaseModel, model_validator

from mlsec_planner.contracts import TEMPLATES, ExperimentConfig, ExperimentConfigBase


@cache
def config_out_model(template: str) -> type[ExperimentConfigBase]:
    """LLM-facing config class of `template` (cached: the same class every call)."""
    cls = TEMPLATES[template]
    fixed = cls.FIXED_FIELDS

    def strip_fixed(_cls: Any, data: Any) -> Any:
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if k not in fixed}
        return data

    name = f"{cls.__name__}LLM"

    def json_schema(_cls: Any, *args: Any, **kwargs: Any) -> dict[str, Any]:
        # The title becomes the tool name; the response parser looks the tool up by the class
        # name, so both must be the same ("<Name>LLM").
        return {**cls.llm_json_schema(), "title": name}

    return type(
        name,
        (cls,),
        {
            "__module__": __name__,
            "_strip_fixed": model_validator(mode="before")(classmethod(strip_fixed)),
            "model_json_schema": classmethod(json_schema),
        },
    )


def finalize_config(template: str, out: BaseModel) -> ExperimentConfig:
    """The validated config: the LLM's fields plus FIXED_FIELDS set by code (the class
    defaults), validated by the real config class."""
    cls = TEMPLATES[template]
    data = out.model_dump(exclude=set(cls.FIXED_FIELDS))
    for name in cls.FIXED_FIELDS:
        data[name] = cls.model_fields[name].default
    return cls.model_validate(data)  # type: ignore[return-value]
