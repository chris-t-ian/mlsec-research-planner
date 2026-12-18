"""Optional Langfuse tracing of planner graph runs (observability, not an eval).

A `RunTracer` adds a Langfuse LangChain callback handler plus run metadata (session id = run id,
tags) to the LangGraph run config. Callbacks propagate from the graph into every node and LLM call,
so one trace per run shows the node spans and each generation with its tokens.

Rules:
- Off unless `tracing.enabled` is true AND both Langfuse keys are set. Always off in demo mode
  (`llm.replay_mode == "replay"` or `sources.demo_mode`): demo mode must work fully offline.
- Never breaks a run: setup and flush failures are logged (class name only) and swallowed.
- Masking in two layers: `mask_payload` on every input/output/metadata payload, and
  `mask_span_attributes` on every string attribute of every span at export time (after
  serialization, so it also covers serialized objects and error messages). Anything that looks
  like an API key or bearer token, and the exact values of the configured secrets, become
  "[REDACTED]". If the export-stage hook raises, Langfuse drops the batch (fails closed).
- `flush()` waits at most `tracing.flush_timeout_s` (daemon thread), so a Langfuse outage delays
  the end of a run by at most that long.
- No module-level client: the Langfuse client is built per call of `make_run_tracer`; the SDK
  reuses one client per public key internally. Tests inject `span_exporter`/`tracer_provider`.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from mlsec_planner.agent.planner.llm_client import redact_secrets
from mlsec_planner.config import Settings

logger = logging.getLogger(__name__)

REDACTED = "[REDACTED]"
TRACE_NAME = "research-planner"
_MIN_SECRET_LEN = 6  # shorter values would redact ordinary words


def disabled_reason(settings: Settings) -> str | None:
    """Why tracing is off for these settings, or None when it may run."""
    if not settings.tracing.enabled:
        return "disabled in settings (tracing.enabled)"
    if settings.llm.replay_mode == "replay" or settings.sources.demo_mode:
        return "demo mode is offline"
    if not settings.langfuse_public_key or settings.langfuse_secret_key is None:
        return "LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY not set"
    if not settings.langfuse_secret_key.get_secret_value():
        return "LANGFUSE_SECRET_KEY is empty"
    return None


def secret_values(settings: Settings) -> tuple[str, ...]:
    """Exact secret strings from the settings that must never reach a trace."""
    values: list[str] = []
    for name in (
        "openrouter_api_key",
        "semantic_scholar_api_key",
        "openalex_api_key",
        "demo_password",
        "chainlit_auth_secret",
        "langfuse_secret_key",
    ):
        secret = getattr(settings, name, None)
        if secret is None:
            continue
        value = secret.get_secret_value()
        if len(value) >= _MIN_SECRET_LEN:
            values.append(value)
    return tuple(sorted(set(values), key=len, reverse=True))


def mask_payload(data: Any, secrets: Iterable[str] = ()) -> Any:
    """Recursively redact secrets in str / dict / list / tuple payloads; other values pass."""
    secrets = tuple(secrets)
    if isinstance(data, str):
        for value in secrets:
            data = data.replace(value, REDACTED)
        return redact_secrets(data)
    if isinstance(data, Mapping):
        return {key: mask_payload(value, secrets) for key, value in data.items()}
    if isinstance(data, list):
        return [mask_payload(value, secrets) for value in data]
    if isinstance(data, tuple):
        return tuple(mask_payload(value, secrets) for value in data)
    return data


def _mask_attr(value: Any, secrets: tuple[str, ...]) -> Any:
    if isinstance(value, str):
        return mask_payload(value, secrets)
    if isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value):
        return tuple(mask_payload(v, secrets) for v in value)
    return value


def mask_span_attributes(spans: Mapping[Any, Any], secrets: Iterable[str]) -> dict[Any, Any]:
    """{span id: {attribute: masked value}} for every attribute whose masked value differs.
    `spans` maps ids to objects with an `attributes` mapping (Langfuse OtelSpanData)."""
    secrets = tuple(secrets)
    patches: dict[Any, Any] = {}
    for identifier, span in spans.items():
        updates = {}
        for key, value in span.attributes.items():
            masked = _mask_attr(value, secrets)
            if masked != value and not (isinstance(value, list) and tuple(value) == masked):
                updates[key] = masked
        if updates:
            patches[identifier] = updates
    return patches


def _otel_span_masker(secrets: tuple[str, ...]) -> Any:
    from langfuse.types import MaskOtelSpansResult, OtelSpanPatch

    def mask_otel_spans(*, params: Any) -> Any:
        patches = mask_span_attributes(params.spans, secrets)
        return MaskOtelSpansResult(
            span_patches={i: OtelSpanPatch(set_attributes=u) for i, u in patches.items()}
        )

    return mask_otel_spans


def _masking_handler_class(secrets: tuple[str, ...]) -> Any:
    """Langfuse CallbackHandler whose error status text is masked where it is created: the
    OTel span status (`Status(ERROR, description=...)`) is exported as is and cannot be
    patched by `mask_otel_spans`. Residual: a LangChain ToolMessage with status "error" sets
    the status from its content directly (our tool texts come from the source wrappers,
    which redact secrets already)."""
    from langfuse.langchain import CallbackHandler

    class MaskingCallbackHandler(CallbackHandler):  # type: ignore[misc]
        def _get_error_level_and_status_message(self, error: BaseException) -> Any:
            level, message = super()._get_error_level_and_status_message(error)
            return level, mask_payload(message, secrets)

    return MaskingCallbackHandler


@dataclass
class RunTracer:
    """Per-run tracing handle. `client` needs `flush()`; `handler_factory` builds a fresh
    LangChain callback handler per run."""

    client: Any
    handler_factory: Any
    flush_timeout_s: float
    tags: tuple[str, ...] = field(default_factory=tuple)

    def run_config(
        self, config: Mapping[str, Any], run_id: str, tags: Iterable[str] = ()
    ) -> dict[str, Any]:
        """Copy of `config` with the Langfuse callback and run metadata added. On any error the
        config comes back unchanged (tracing never stops a run)."""
        try:
            handler = self.handler_factory()
        except Exception as exc:
            logger.warning("Langfuse handler setup failed (%s); run not traced", type(exc).__name__)
            return dict(config)
        out = dict(config)
        out["callbacks"] = [*(out.get("callbacks") or []), handler]
        metadata = dict(out.get("metadata") or {})
        metadata["langfuse_session_id"] = run_id
        metadata["langfuse_tags"] = [*self.tags, *tags]
        out["metadata"] = metadata
        out.setdefault("run_name", TRACE_NAME)
        return out

    def flush(self) -> None:
        """Send buffered spans, waiting at most `flush_timeout_s`; errors are logged, never
        raised. A flush still running after the timeout continues in a daemon thread."""

        def run() -> None:
            try:
                self.client.flush()
            except Exception as exc:
                logger.warning("Langfuse flush failed (%s)", type(exc).__name__)

        worker = threading.Thread(target=run, name="langfuse-flush", daemon=True)
        worker.start()
        worker.join(self.flush_timeout_s)
        if worker.is_alive():
            logger.warning("Langfuse flush still running after %.0f s", self.flush_timeout_s)


def make_run_tracer(
    settings: Settings,
    *,
    tags: Iterable[str] = (),
    span_exporter: Any = None,
    tracer_provider: Any = None,
) -> RunTracer | None:
    """A RunTracer, or None when tracing is off or its setup failed (reason logged)."""
    try:
        reason = disabled_reason(settings)
    except Exception as exc:  # e.g. a settings object without a tracing section
        logger.warning("Langfuse tracing off: settings unreadable (%s)", type(exc).__name__)
        return None
    if reason is not None:
        logger.info("Langfuse tracing off: %s", reason)
        return None
    secrets = secret_values(settings)
    public_key = settings.langfuse_public_key
    secret_key = settings.langfuse_secret_key
    assert public_key is not None and secret_key is not None  # disabled_reason checked both
    try:
        from langfuse import Langfuse

        handler_class = _masking_handler_class(secrets)

        client = Langfuse(
            public_key=public_key,
            secret_key=secret_key.get_secret_value(),
            base_url=settings.tracing.base_url,
            environment=settings.tracing.environment,
            timeout=max(1, int(settings.tracing.flush_timeout_s)),
            mask=lambda *, data, **_: mask_payload(data, secrets),
            mask_otel_spans=_otel_span_masker(secrets),
            span_exporter=span_exporter,
            tracer_provider=tracer_provider,
        )
    except Exception as exc:
        logger.warning("Langfuse setup failed (%s); runs not traced", type(exc).__name__)
        return None
    return RunTracer(
        client=client,
        handler_factory=lambda: handler_class(public_key=public_key),
        flush_timeout_s=settings.tracing.flush_timeout_s,
        tags=tuple(tags),
    )
