"""scripts/plot_eval.py renders every figure from synthetic inputs into tmp_path (headless)."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

pytest.importorskip("matplotlib")

from test_plot_data import _report, _summary

from mlsec_planner.config import PROJECT_ROOT


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "plot_eval_under_test", PROJECT_ROOT / "scripts" / "plot_eval.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_run(path: Path, summary: dict[str, Any]) -> Path:
    path.mkdir(parents=True)
    (path / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    return path


_EXTERNAL = re.compile(r"""(?:href|src)\s*=\s*["'](?!#|data:)""")


def _assert_figures(out: Path, stems: list[str]) -> None:
    for stem in stems:
        svg, png = out / f"{stem}.svg", out / f"{stem}.png"
        assert png.is_file() and png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        text = svg.read_text(encoding="utf-8")
        assert text.lstrip().startswith("<?xml") and "<svg" in text
        assert not _EXTERNAL.search(text), f"{svg.name} has an external reference"
        assert "@import" not in text and "url(http" not in text


def test_run_dir_default_out(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = _write_run(tmp_path / "20990101-000000", _summary())
    assert _script().main(["--run-dir", str(run)]) == 0
    _assert_figures(run / "figures", ["overall_metrics", "per_item_heatmap", "cost_per_run"])
    assert len(capsys.readouterr().out.splitlines()) == 6


def test_compare_and_critic(tmp_path: Path) -> None:
    a = _write_run(tmp_path / "a", _summary())
    other = _summary()
    other["overall"]["verdict_accuracy"]["estimate"] = 0.6
    b = _write_run(tmp_path / "b", other)
    critic = tmp_path / "rep.json"
    critic.write_text(json.dumps(_report()), encoding="utf-8")
    out = tmp_path / "figs"
    argv = ["--compare", str(a), str(b), "--labels", "before", "after"]
    argv += ["--critic", str(critic), "--out", str(out)]
    assert _script().main(argv) == 0
    _assert_figures(out, ["compare", "critic_o3"])
    assert not (a / "figures").exists()


def test_word_refused_in_labels(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    a = _write_run(tmp_path / "a", _summary())
    b = _write_run(tmp_path / "b", _summary())
    argv = ["--compare", str(a), str(b), "--labels", "novel", "b", "--out", str(tmp_path / "o")]
    assert _script().main(argv) == 2
    assert "Plotting failed" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


def test_missing_summary_is_friendly(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _script().main(["--run-dir", str(tmp_path / "nope")]) == 2
    err = capsys.readouterr().err
    assert "cannot read" in err and "Traceback" not in err


def test_needs_an_input() -> None:
    with pytest.raises(SystemExit):
        _script().main([])
    with pytest.raises(SystemExit):
        _script().main(["--critic", "x.json"])  # no --out without --run-dir
