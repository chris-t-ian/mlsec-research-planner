"""Domain tools for the agent (LangChain StructuredTools returning ToolResult)."""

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
from mlsec_planner.tools.dp import dp_accountant
from mlsec_planner.tools.registry import build_tools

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
    "dp_accountant",
    "parse_arxiv_id",
]
