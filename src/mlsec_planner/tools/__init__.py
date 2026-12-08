"""Domain tools for the agent (LangChain StructuredTools returning ToolResult).

Public names are resolved lazily (PEP 562) so that importing a subpackage such as
`mlsec_planner.tools.sources` does not load the legacy tool registry.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mlsec_planner.tools.arxiv_ids import ArxivId, ArxivIdError, parse_arxiv_id
    from mlsec_planner.tools.arxiv_tools import (
        arxiv_ingest_request,
        arxiv_search,
        bibtex_export,
        confirm_ingest,
    )
    from mlsec_planner.tools.base import (
        IndexKnowledgeBase,
        KnowledgeBase,
        StaticKnowledgeBase,
        ToolDeps,
        default_deps,
    )
    from mlsec_planner.tools.citations import citation_graph
    from mlsec_planner.tools.registry import build_tools

_EXPORTS: dict[str, str] = {
    "ArxivId": "mlsec_planner.tools.arxiv_ids",
    "ArxivIdError": "mlsec_planner.tools.arxiv_ids",
    "parse_arxiv_id": "mlsec_planner.tools.arxiv_ids",
    "arxiv_ingest_request": "mlsec_planner.tools.arxiv_tools",
    "arxiv_search": "mlsec_planner.tools.arxiv_tools",
    "bibtex_export": "mlsec_planner.tools.arxiv_tools",
    "confirm_ingest": "mlsec_planner.tools.arxiv_tools",
    "IndexKnowledgeBase": "mlsec_planner.tools.base",
    "KnowledgeBase": "mlsec_planner.tools.base",
    "StaticKnowledgeBase": "mlsec_planner.tools.base",
    "ToolDeps": "mlsec_planner.tools.base",
    "default_deps": "mlsec_planner.tools.base",
    "citation_graph": "mlsec_planner.tools.citations",
    "build_tools": "mlsec_planner.tools.registry",
}

__all__ = [
    "ArxivId",
    "ArxivIdError",
    "IndexKnowledgeBase",
    "KnowledgeBase",
    "StaticKnowledgeBase",
    "ToolDeps",
    "arxiv_ingest_request",
    "arxiv_search",
    "bibtex_export",
    "build_tools",
    "citation_graph",
    "confirm_ingest",
    "default_deps",
    "parse_arxiv_id",
]


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_EXPORTS))
