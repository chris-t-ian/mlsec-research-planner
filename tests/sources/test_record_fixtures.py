"""scripts/record_source_fixtures.py, offline: fake transport routed by host, tmp output."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from mlsec_planner.benchmark.novelty import agent_input, load_benchmark
from mlsec_planner.config import PROJECT_ROOT
from mlsec_planner.contracts import Source

KEY = "oa-test-key-123"
S2_BODY = {
    "total": 1,
    "offset": 0,
    "data": [{"paperId": "c" * 40, "title": "Fake", "abstract": "A b."}],
}
ARXIV_BODY = (
    '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry>'
    "<id>http://arxiv.org/abs/9999.00001v1</id><title>Fake</title><summary>A b.</summary>"
    "<published>2024-01-01T00:00:00Z</published></entry></feed>"
)
OA_BODY = {"results": [{"id": "https://openalex.org/W9999001", "title": "Fake"}]}


def _load_script() -> ModuleType:
    path = PROJECT_ROOT / "scripts" / "record_source_fixtures.py"
    spec = importlib.util.spec_from_file_location("record_source_fixtures", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _respond(request: httpx.Request) -> httpx.Response:
    host = request.url.host
    if "semanticscholar" in host:
        return httpx.Response(200, text=json.dumps(S2_BODY))
    if "arxiv" in host:
        return httpx.Response(200, text=ARXIV_BODY)
    if "openalex" in host:
        return httpx.Response(200, text=json.dumps(OA_BODY))
    raise AssertionError(f"unexpected host {host}")


@pytest.fixture(scope="module")
def script() -> ModuleType:
    return _load_script()


@pytest.fixture(scope="module")
def items() -> dict[str, Any]:
    return {i.id: i for i in load_benchmark(PROJECT_ROOT / "benchmarks" / "novelty" / "dev.yaml")}


ALL = [Source.SEMANTIC_SCHOLAR, Source.ARXIV, Source.OPENALEX]


def test_records_files_and_manifest(
    script: ModuleType, items: dict[str, Any], make_infra: Any, tmp_path: Path
) -> None:
    infra, rec = make_infra(_respond, openalex_api_key=SecretStr(KEY))
    out = tmp_path / "fixtures"
    failures = script.record(infra, items, ["dev-01", "dev-03"], ALL, out)
    assert failures == 0
    names = sorted(p.name for p in out.iterdir())
    assert names == sorted(
        [
            "arxiv_search.xml",
            "arxiv_search_dev-03.xml",
            "manifest.json",
            "openalex_search.json",
            "openalex_search_dev-03.json",
            "s2_search.json",
            "s2_search_dev-03.json",
        ]
    )
    assert (out / "arxiv_search.xml").read_text() == ARXIV_BODY
    manifest = json.loads((out / "manifest.json").read_text())
    assert len(manifest) == 6
    assert all(e["parse_error"] is None and e["papers"] == 1 for e in manifest)
    s2_entry = next(e for e in manifest if e["file"] == "s2_search.json")
    assert s2_entry["query"] == " ".join(agent_input(items["dev-01"]).split())
    assert len(rec.requests) == 6  # one live request per (idea, source); parse hits the cache
    for p in out.iterdir():
        assert KEY not in p.read_text()


def test_query_is_the_idea_only(script: ModuleType, items: dict[str, Any]) -> None:
    q = script._query(agent_input(items["dev-01"]))
    assert len(q) <= 300
    item = items["dev-01"]
    assert item.why not in q and str(item.expected_verdict) not in q


def test_openalex_without_key_records_unauthenticated(
    script: ModuleType, items: dict[str, Any], make_infra: Any, tmp_path: Path
) -> None:
    """Chris, 2026-12-10: the key is optional, so recording no longer skips OpenAlex
    (replaces test_openalex_without_key_is_skipped)."""
    infra, rec = make_infra(_respond)
    out = tmp_path / "fixtures"
    assert script.record(infra, items, ["dev-01"], [Source.OPENALEX], out) == 0
    assert len(rec.requests) == 1 and "api_key" not in rec.requests[0].url.params
    assert (out / "openalex_search.json").exists()
    assert "api_key" not in (out / "manifest.json").read_text()


def test_failures_are_counted_and_manifest_merges(
    script: ModuleType, items: dict[str, Any], make_infra: Any, tmp_path: Path
) -> None:
    out = tmp_path / "fixtures"
    ok_infra, _ = make_infra(_respond)
    script.record(ok_infra, items, ["dev-01"], [Source.ARXIV], out)
    bad_infra, _ = make_infra(lambda r: httpx.Response(404))
    assert script.record(bad_infra, items, ["dev-03"], [Source.SEMANTIC_SCHOLAR], out) == 1
    manifest = json.loads((out / "manifest.json").read_text())
    assert [e["file"] for e in manifest] == ["arxiv_search.xml"]  # kept, not overwritten


def _s2_disabled(make_infra: Any) -> Any:
    from http_fakes import BASE_SETTINGS

    s2 = BASE_SETTINGS.sources.semantic_scholar.model_copy(update={"enabled": False})
    sources = BASE_SETTINGS.sources.model_copy(update={"semantic_scholar": s2})
    return make_infra(_respond, sources=sources)


def test_naming_a_disabled_source_raises_the_friendly_error(
    script: ModuleType, items: dict[str, Any], make_infra: Any, tmp_path: Path
) -> None:
    from mlsec_planner.tools.sources.factory import SourceDisabledError

    infra, rec = _s2_disabled(make_infra)
    with pytest.raises(SourceDisabledError, match="semantic_scholar"):
        script.record(infra, items, ["dev-01"], [Source.ARXIV, Source.SEMANTIC_SCHOLAR], tmp_path)
    assert rec.requests == []


def test_default_sources_skip_a_disabled_source_with_a_notice(
    script: ModuleType, make_infra: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    infra, _ = _s2_disabled(make_infra)
    chosen = script.default_sources(infra.settings)
    assert Source.SEMANTIC_SCHOLAR not in chosen
    assert set(chosen) == {Source.ARXIV, Source.OPENALEX}
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1 and "semantic_scholar" in out[0]


def test_main_exits_2_for_a_named_disabled_source_and_creates_no_out_dir(
    script: ModuleType,
    make_infra: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    infra, rec = _s2_disabled(make_infra)
    monkeypatch.setattr(script, "get_settings", lambda: infra.settings)
    monkeypatch.setattr(script, "build_infra", lambda settings: infra)
    out = tmp_path / "never"
    code = script.main(["--sources", "semantic_scholar", "--out", str(out)])
    assert code == 2
    err = capsys.readouterr().err
    assert "semantic_scholar" in err and "Traceback" not in err
    assert not out.exists()  # --out is created only after the source check
    assert rec.requests == []
