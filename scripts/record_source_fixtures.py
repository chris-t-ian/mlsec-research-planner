"""Record real literature-source responses as offline test fixtures.

    uv run python scripts/record_source_fixtures.py                 # dev-01 and dev-03
    uv run python scripts/record_source_fixtures.py --ideas dev-01 --sources arxiv

Network: one search per (idea, source) through the normal source stack (shared rate
limiters: arXiv 1 request / 3 s, Semantic Scholar ~1 / s; retries; cache). Free APIs only,
no LLM calls. OpenAlex uses OPENALEX_API_KEY from .env if set, else records unauthenticated.

The query is the benchmark idea text only (benchmark.novelty.agent_input: never labels).
Raw bodies go to tests/fixtures/sources/:
    first idea:   s2_search.json, arxiv_search.xml, openalex_search.json
    other ideas:  s2_search_<id>.json, arxiv_search_<id>.xml, openalex_search_<id>.json
plus manifest.json (idea, query, source, date; no API keys). The responses also land in
the persistent source cache (paths.cache_dir), which warms the demo-mode cache.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from mlsec_planner.benchmark.novelty import BenchmarkItem, agent_input, load_benchmark
from mlsec_planner.config import PROJECT_ROOT, Settings, get_settings
from mlsec_planner.contracts import SearchRequest, Source
from mlsec_planner.tools.sources._common import HttpSourceClient
from mlsec_planner.tools.sources._http import Fetched
from mlsec_planner.tools.sources.factory import (
    SourceDisabledError,
    SourceInfra,
    build_infra,
    build_source_clients,
    is_enabled,
)

OUT_DIR = PROJECT_ROOT / "tests" / "fixtures" / "sources"
BENCHMARK = PROJECT_ROOT / "benchmarks" / "novelty" / "dev.yaml"
FILES = {
    Source.SEMANTIC_SCHOLAR: ("s2_search", ".json"),
    Source.ARXIV: ("arxiv_search", ".xml"),
    Source.OPENALEX: ("openalex_search", ".json"),
}
SOURCE_NAMES = {s.value: s for s in FILES}


def _query(idea: str) -> str:
    text = " ".join(idea.split())
    if len(text) <= 300:
        return text
    return text[:300].rsplit(" ", 1)[0]


def _filename(source: Source, idea_id: str, first: bool) -> str:
    stem, ext = FILES[source]
    return f"{stem}{ext}" if first else f"{stem}_{idea_id}{ext}"


def record(
    infra: SourceInfra,
    items: dict[str, BenchmarkItem],
    ideas: list[str],
    sources: list[Source],
    out: Path,
    max_results: int = 10,
) -> int:
    """Record one search per (idea, source) into ``out``; returns the number of failures."""
    clients = build_source_clients(infra, None, sources)  # a disabled source raises
    out.mkdir(parents=True, exist_ok=True)  # only after the source check
    manifest_path = out / "manifest.json"
    manifest: dict[str, dict[str, object]] = {}
    if manifest_path.exists():
        manifest = {e["file"]: e for e in json.loads(manifest_path.read_text(encoding="utf-8"))}
    failures = 0
    for n, idea_id in enumerate(ideas):
        query = _query(agent_input(items[idea_id]))
        req = SearchRequest(query=query, max_results=max_results)
        for source in sources:
            client = clients[source]
            assert isinstance(client, HttpSourceClient)
            pre = client.precheck(req)
            if pre is not None:
                print(f"[skip] {idea_id} {source.value}: {pre[1]}")
                continue
            r = client.request(req)
            got = client.fetcher.get(r.url, r.params, query=query, headers=r.headers)
            if not isinstance(got, Fetched):
                failures += 1
                print(f"[fail] {idea_id} {source.value}: {got.kind}: {got.message}")
                continue
            parsed = client.search(req)  # served from the cache just filled
            path = out / _filename(source, idea_id, first=n == 0)
            path.write_text(got.body, encoding="utf-8")
            manifest[path.name] = {
                "file": path.name,
                "idea": idea_id,
                "source": source.value,
                "query": query,
                "max_results": max_results,
                "recorded": dt.date.today().isoformat(),
                "from_cache": got.from_cache,
                "papers": len(parsed.papers),
                "passages": len(parsed.passages),
                "parse_error": parsed.error.message if parsed.error else None,
            }
            print(
                f"[ok] {idea_id} {source.value}: {path.name} ({len(parsed.papers)} papers, "
                f"{len(parsed.passages)} passages{', from cache' if got.from_cache else ''})"
            )
    entries = [manifest[k] for k in sorted(manifest)]
    manifest_path.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    return failures


def default_sources(settings: Settings) -> list[Source]:
    """Every enabled source of SOURCE_NAMES; a disabled one is skipped with a one-line notice."""
    chosen = []
    for source in SOURCE_NAMES.values():
        if is_enabled(settings, source):
            chosen.append(source)
        else:
            print(f"[skip] {source.value}: disabled in config/settings.yaml")
    return chosen


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--ideas", nargs="+", default=["dev-01", "dev-03"])
    ap.add_argument(
        "--sources",
        nargs="+",
        choices=sorted(SOURCE_NAMES),
        default=None,
        help="sources to record (default: all enabled sources; naming a disabled one is an error)",
    )
    ap.add_argument("--max-results", type=int, default=10)
    ap.add_argument("--benchmark", type=Path, default=BENCHMARK)
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    args = ap.parse_args(argv)

    settings = get_settings()
    if settings.sources.demo_mode:
        print("sources.demo_mode is on: nothing can be recorded.", file=sys.stderr)
        return 2
    items = {item.id: item for item in load_benchmark(args.benchmark)}
    missing = [i for i in args.ideas if i not in items]
    if missing:
        print(f"unknown idea id(s): {', '.join(missing)}", file=sys.stderr)
        return 2
    infra = build_infra(settings)
    try:
        sources = (
            default_sources(settings)
            if args.sources is None
            else [SOURCE_NAMES[n] for n in args.sources]
        )
        failures = record(infra, items, args.ideas, sources, args.out, args.max_results)
    except SourceDisabledError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    finally:
        infra.close()
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
