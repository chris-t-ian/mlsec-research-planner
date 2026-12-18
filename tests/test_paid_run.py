"""scripts/paid_run.py offline: injected usage, temp ledger, fake runner. Nothing is started."""

from __future__ import annotations

import datetime as dt
import importlib.util
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from mlsec_planner.config import PROJECT_ROOT

HEADER = (
    "# ledger\n\n"
    "| date | command | question | stop criterion | usage before | usage after | billed "
    "| day sum | total |\n"
    "|---|---|---|---|---|---|---|---|---|\n"
)
BACKFILL = (
    "| 2026-12-15 | backfill | see log | caps | 17.4232 | 18.2829 | 0.8597 | 0.8597 | 0.8597 |"
)
E2E = [
    "uv",
    "run",
    "python",
    "scripts/run_planner_e2e.py",
    "--idea-id",
    "dev-01",
    "--budget",
    "0.15",
]
BERLIN = ZoneInfo("Europe/Berlin")


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "paid_run_under_test", PROJECT_ROOT / "scripts" / "paid_run.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pr = _load()


def _ledger(tmp_path: Path, rows: list[str] | None = None) -> Path:
    path = tmp_path / "ledger.md"
    path.write_text(HEADER + "\n".join(rows if rows is not None else [BACKFILL]) + "\n")
    return path


def _at(day: str = "2026-12-16", hour: int = 12) -> Any:
    y, m, d = (int(x) for x in day.split("-"))
    return lambda: dt.datetime(y, m, d, hour, tzinfo=BERLIN)


class Usage:
    def __init__(self, *values: dict[str, Any] | Exception) -> None:
        self.values = list(values)
        self.calls = 0

    def __call__(self) -> dict[str, Any]:
        v = self.values[min(self.calls, len(self.values) - 1)]
        self.calls += 1
        if isinstance(v, Exception):
            raise v
        return v


def _u(usage: float = 18.2829, remaining: float = 10.0) -> dict[str, Any]:
    return {"usage": usage, "limit": 30, "limit_remaining": remaining}


def _call(
    tmp_path: Path,
    *,
    usage: Usage | None = None,
    ledger: Path | None = None,
    command: list[str] | None = None,
    runs: int = 1,
    cap: str = "0.15",
    extra: list[str] | None = None,
    runner: Any = None,
    now: Any = None,
) -> tuple[int, list[str], Path, list[list[str]]]:
    path = ledger or _ledger(tmp_path)
    out: list[str] = []
    ran: list[list[str]] = []

    def fake_runner(argv: list[str]) -> int:
        ran.append(argv)
        return 0

    argv = [
        "--question",
        "does X hold?",
        "--stop",
        "one run",
        "--runs",
        str(runs),
        "--cap-per-run",
        cap,
        *(extra or []),
        "--",
        *(command or E2E),
    ]
    code = pr.run(
        argv,
        usage_fn=usage or Usage(_u()),
        ledger_path=path,
        now=now or _at("2026-12-16"),
        runner=runner or fake_runner,
        run_budget=Decimal("0.15"),
        out=out.append,
    )
    return code, out, path, ran


def _rows(path: Path) -> list[dict[str, str]]:
    return pr.parse_ledger(path.read_text())


# --- refusals ---------------------------------------------------------------------------


def test_cap_above_run_budget(tmp_path: Path) -> None:
    code, out, path, ran = _call(tmp_path, cap="0.20")
    assert code != 0 and "run_budget_usd" in out[0] and not ran
    assert len(_rows(path)) == 1


def test_day_cap(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path, [BACKFILL.replace("2026-12-15", "2026-12-16")])
    code, out, path, ran = _call(tmp_path, ledger=ledger)
    assert code != 0 and "Day cap" in out[0] and not ran
    assert len(_rows(path)) == 1


def test_day_cap_boundary_exactly_fits(tmp_path: Path) -> None:
    row = "| 2026-12-16 | x | q | s | 18.2829 | 18.6329 | 0.3500 | 0.3500 | 0.3500 |"
    ledger = _ledger(tmp_path, [row])
    code, _, _, ran = _call(tmp_path, ledger=ledger, usage=Usage(_u(18.6329)))
    assert code == 0 and len(ran) == 1


def test_total_cap(tmp_path: Path) -> None:
    row = "| 2026-12-10 | x | q | s | 1 | 18.2829 | 2.9000 | 2.9000 | 2.9000 |"
    code, out, _, ran = _call(tmp_path, ledger=_ledger(tmp_path, [row]))
    assert code != 0 and "Total cap" in out[0] and not ran


def test_reserve(tmp_path: Path) -> None:
    code, out, _, ran = _call(tmp_path, usage=Usage(_u(remaining=2.60)))
    assert code != 0 and "Reserve" in out[0] and not ran


def test_reserve_boundary_exactly_fits(tmp_path: Path) -> None:
    code, _, _, ran = _call(tmp_path, usage=Usage(_u(remaining=2.65), _u(18.4)))
    assert code == 0 and ran


def test_unknown_remaining_refuses(tmp_path: Path) -> None:
    code, out, _, ran = _call(tmp_path, usage=Usage({"usage": 18.2829, "limit": None}))
    assert code != 0 and "reserve" in out[0] and not ran


def test_remaining_from_limit_when_field_missing(tmp_path: Path) -> None:
    code, _, _, ran = _call(tmp_path, usage=Usage({"usage": 18.2829, "limit": 30}, _u(18.3)))
    assert code == 0 and ran


def test_unexplained_spend_b6(tmp_path: Path) -> None:
    code, out, path, ran = _call(tmp_path, usage=Usage(_u(18.4000)))
    assert code != 0 and "Unexplained spend" in out[0] and "stop all paid runs" in out[0].lower()
    assert not ran and len(_rows(path)) == 1


def test_small_drift_is_tolerated(tmp_path: Path) -> None:
    code, _, _, ran = _call(tmp_path, usage=Usage(_u(18.3300), _u(18.4)))
    assert code == 0 and ran


def test_usage_going_down_also_refused(tmp_path: Path) -> None:
    code, out, _, _ = _call(tmp_path, usage=Usage(_u(18.0)))
    assert code != 0 and "Unexplained spend" in out[0]


@pytest.mark.parametrize(
    "command",
    [
        ["uv", "run", "python", "scripts/run_bakeoff.py", "--budget-per-run", "0.1"],
        ["rm", "-rf", "x.py"],
        ["uv", "run", "python", "scripts/smoke_llm.py"],
        ["bash", "scripts/run_eval.py", "--budget-per-run", "0.1"],
        ["python", "../scripts/run_eval.py", "--budget-per-run", "0.1"],
    ],
)
def test_allow_list(tmp_path: Path, command: list[str]) -> None:
    code, out, _, ran = _call(tmp_path, command=command)
    assert code != 0 and out[0].startswith("Refused") and not ran


@pytest.mark.parametrize(
    "arg",
    [
        ["--benchmark", "benchmarks/novelty/test.yaml"],
        ["--benchmark=benchmarks/novelty/test_v1.yaml"],
        ["--benchmark", "/abs/benchmarks/novelty/test-set.yml"],
        ["--cases", "benchmarks/planted_o3_heldout.yaml"],
        ["--allow-test-set"],
    ],
)
def test_test_set_refused(tmp_path: Path, arg: list[str]) -> None:
    cmd = ["uv", "run", "python", "scripts/run_eval.py", "--budget-per-run", "0.1", *arg]
    code, out, _, ran = _call(tmp_path, command=cmd)
    assert code != 0 and "Test-set" in out[0] and not ran


def test_dev_benchmark_allowed(tmp_path: Path) -> None:
    cmd = ["uv", "run", "python", "scripts/run_eval.py", "--budget-per-run", "0.1"]
    cmd += ["--benchmark", "benchmarks/novelty/dev.yaml"]
    code, _, _, ran = _call(tmp_path, command=cmd, usage=Usage(_u(), _u(18.3)))
    assert code == 0 and ran


def test_missing_budget_flag(tmp_path: Path) -> None:
    cmd = ["uv", "run", "python", "scripts/run_eval.py", "--max-total", "0.1"]
    code, out, _, ran = _call(tmp_path, command=cmd)
    assert code != 0 and "--budget-per-run" in out[0] and not ran
    code, out, _, ran = _call(tmp_path, command=E2E[:-2])  # parser requires --budget
    assert code != 0 and not ran


def test_budget_flag_too_high(tmp_path: Path) -> None:
    code, out, _, ran = _call(tmp_path, command=[*E2E[:-1], "0.16"])
    assert code != 0 and "0.16" in out[0] and not ran


def test_budget_flag_equals_form_and_garbage(tmp_path: Path) -> None:
    cmd = [*E2E[:-2], "--budget=abc"]
    code, out, _, ran = _call(tmp_path, command=cmd)
    assert code != 0 and "do not parse" in out[0] and not ran


def test_max_total_must_fit_worst_case(tmp_path: Path) -> None:
    cmd = ["uv", "run", "python", "scripts/run_eval.py", "--budget-per-run", "0.1"]
    cmd += ["--max-total", "0.5"]
    code, out, _, ran = _call(tmp_path, command=cmd, runs=2, cap="0.15")
    assert code != 0 and "--max-total" in out[0] and not ran


def test_replay_judge_max_total_is_its_budget(tmp_path: Path) -> None:
    cmd = ["uv", "run", "python", "scripts/replay_judge.py", "--context", "c.sqlite"]
    cmd += ["--config", "judge.md:model", "--max-total", "0.14"]
    code, _, _, ran = _call(tmp_path, command=cmd, usage=Usage(_u(), _u(18.3)))
    assert code == 0 and ran
    code, _out, _, ran = _call(tmp_path, command=[*cmd[:-1], "0.20"])
    assert code != 0 and not ran


def test_run_deepeval_max_total_is_its_budget(tmp_path: Path) -> None:
    cmd = ["scripts/run_deepeval.py", "--run-dir", "runs/eval/x", "--max-total", "0.40"]
    code, _, _, ran = _call(tmp_path, command=cmd, runs=3, cap="0.15", usage=Usage(_u(), _u(18.3)))
    assert code == 0 and ran
    code, _out, _, ran = _call(tmp_path, command=[*cmd[:-1], "0.50"], runs=3, cap="0.15")
    assert code != 0 and not ran  # above runs x cap


def test_run_deepeval_test_set_refused(tmp_path: Path) -> None:
    base = ["scripts/run_deepeval.py", "--run-dir", "runs/eval/x", "--max-total", "0.10"]
    for extra in (["--allow-test-set"], ["--benchmark", "benchmarks/novelty/test.yaml"]):
        code, out, _, ran = _call(tmp_path, command=[*base, *extra])
        assert code != 0 and "B7" in out[0] and not ran


def test_incomplete_ledger_row_refuses(tmp_path: Path) -> None:
    row = "| 2026-12-16 | x | q | s | 18.2829 | pending | pending | pending | pending |"
    code, out, _, ran = _call(tmp_path, ledger=_ledger(tmp_path, [BACKFILL, row]))
    assert code != 0 and "incomplete" in out[0] and not ran


# --- ledger -----------------------------------------------------------------------------


def test_parse_ledger_skips_header_and_separator(tmp_path: Path) -> None:
    rows = _rows(_ledger(tmp_path))
    assert len(rows) == 1 and rows[0]["billed"] == "0.8597" and rows[0]["date"] == "2026-12-15"


def test_append_then_complete(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    before_text = ledger.read_text()
    usage = Usage(_u(18.2829), _u(18.3829))
    seen: list[str] = []

    def runner(argv: list[str]) -> int:
        seen.append(ledger.read_text())
        return 0

    code, out, path, _ = _call(tmp_path, ledger=ledger, usage=usage, runner=runner)
    assert code == 0
    # the pending row existed while the command ran
    assert "pending" in seen[0] and len(pr.parse_ledger(seen[0])) == 2
    rows = _rows(path)
    assert len(rows) == 2
    new = rows[1]
    assert new["date"] == "2026-12-16" and new["question"] == "does X hold?"
    assert new["usage before"] == "18.2829" and new["usage after"] == "18.3829"
    assert new["billed"] == "0.1000" and new["day sum"] == "0.1000"
    assert new["total"] == "0.9597"
    # earlier rows byte-identical, preamble untouched
    assert BACKFILL in path.read_text() and path.read_text().startswith(before_text.split("|")[0])
    assert any("Billed $0.1000" in o for o in out)


def test_day_sum_accumulates_same_day(tmp_path: Path) -> None:
    row = "| 2026-12-16 | x | q | s | 18.2829 | 18.3329 | 0.0500 | 0.0500 | 0.9097 |"
    ledger = _ledger(tmp_path, [BACKFILL, row])
    usage = Usage(_u(18.3329), _u(18.4329))
    _, _, path, _ = _call(tmp_path, ledger=ledger, usage=usage)
    assert _rows(path)[-1]["day sum"] == "0.1500" and _rows(path)[-1]["total"] == "1.0097"


def test_completion_after_failing_command(tmp_path: Path) -> None:
    usage = Usage(_u(), _u(18.31))

    def boom(argv: list[str]) -> int:
        raise RuntimeError("crash")

    with pytest.raises(RuntimeError):
        _call(tmp_path, usage=usage, runner=boom, ledger=(led := _ledger(tmp_path)))
    new = _rows(led)[-1]
    assert new["usage after"] == "18.3100" and new["billed"] == "0.0271"


def test_nonzero_exit_code_is_returned_and_row_completed(tmp_path: Path) -> None:
    led = _ledger(tmp_path)
    code, _, _, _ = _call(tmp_path, ledger=led, usage=Usage(_u(), _u(18.3)), runner=lambda a: 3)
    assert code == 3 and _rows(led)[-1]["usage after"] == "18.3000"


def test_completion_on_ctrl_c(tmp_path: Path) -> None:
    def interrupt(argv: list[str]) -> int:
        raise KeyboardInterrupt

    led = _ledger(tmp_path)
    code, _, _, _ = _call(tmp_path, ledger=led, usage=Usage(_u(), _u(18.3)), runner=interrupt)
    assert code == 130 and _rows(led)[-1]["billed"] == "0.0171"


def test_usage_unreadable_afterwards(tmp_path: Path) -> None:
    led = _ledger(tmp_path)
    usage = Usage(_u(), RuntimeError("sk-secret down"))
    code, out, _, _ = _call(tmp_path, ledger=led, usage=usage)
    new = _rows(led)[-1]
    assert code == 0 and new["usage after"] == "unknown" and new["billed"] == "unknown"
    assert any("unknown" in o for o in out) and not any("sk-secret" in o for o in out)


def test_dry_run_writes_nothing_and_runs_nothing(tmp_path: Path) -> None:
    led = _ledger(tmp_path)
    before = led.read_text()
    usage = Usage(_u())
    code, out, _, ran = _call(tmp_path, ledger=led, usage=usage, extra=["--dry-run"])
    assert code == 0 and not ran and led.read_text() == before and usage.calls == 1
    assert "Dry run OK" in out[0] and "pending" in out[0]


def test_dry_run_still_refuses(tmp_path: Path) -> None:
    code, out, _, _ = _call(tmp_path, extra=["--dry-run"], cap="0.9")
    assert code != 0 and out[0].startswith("Refused")


def test_pipes_in_text_do_not_break_the_table(tmp_path: Path) -> None:
    led = _ledger(tmp_path)
    pr.run(
        [
            "--question",
            "a | b",
            "--stop",
            "c\nd",
            "--runs",
            "1",
            "--cap-per-run",
            "0.15",
            "--",
            *E2E,
        ],
        usage_fn=Usage(_u(), _u(18.3)),
        ledger_path=led,
        now=_at(),
        runner=lambda a: 0,
        run_budget=Decimal("0.15"),
        out=lambda s: None,
    )
    new = _rows(led)[-1]
    assert new["question"] == "a / b" and new["stop criterion"] == "c d"


# --- Europe/Berlin day boundary ---------------------------------------------------------


def test_day_boundary_uses_berlin_not_utc(tmp_path: Path) -> None:
    # 2026-12-15 23:30 UTC is already 2026-12-16 00:30 in Berlin: the Dec 15 backfill row
    # (0.8597, over the day cap) must not count.
    now = lambda: dt.datetime(2026, 12, 15, 23, 30, tzinfo=dt.UTC)  # noqa: E731
    code, _, path, ran = _call(tmp_path, now=now, usage=Usage(_u(), _u(18.3)))
    assert code == 0 and ran
    assert _rows(path)[-1]["date"] == "2026-12-16"


def test_day_boundary_just_before_midnight_berlin(tmp_path: Path) -> None:
    now = lambda: dt.datetime(2026, 12, 15, 22, 30, tzinfo=dt.UTC)  # noqa: E731
    code, out, _, ran = _call(tmp_path, now=now)
    assert code != 0 and "Day cap" in out[0] and not ran


def test_key_never_printed_by_default_usage(tmp_path: Path) -> None:
    # default_usage would need the network and the key; the wrapper's output contains only
    # numbers from the injected usage dict.
    code, out, _, _ = _call(tmp_path, usage=Usage(_u(), _u(18.3)))
    assert code == 0 and all("sk-" not in o for o in out)


def test_empty_command_refused(tmp_path: Path) -> None:
    out: list[str] = []
    code = pr.run(
        ["--question", "q", "--stop", "s", "--runs", "1", "--cap-per-run", "0.15", "--"],
        usage_fn=Usage(_u()),
        ledger_path=_ledger(tmp_path),
        now=_at(),
        runner=lambda a: 0,
        run_budget=Decimal("0.15"),
        out=out.append,
    )
    assert code != 0 and "No command" in out[0]


# --- reviewer fixes: abbreviations, store_true, lock, NaN, symlinks ----------------------

EVAL = ["uv", "run", "python", "scripts/run_eval.py"]
JUDGE = ["uv", "run", "python", "scripts/replay_judge.py", "--context", "c.sqlite"]
JUDGE += ["--config", "j.md:m"]


@pytest.mark.parametrize(
    "command",
    [
        [*E2E, "--budg", "5"],
        [*E2E[:-1], "0.15", "--budg=5"],
        [*EVAL, "--budget-per-run", "0.15", "--max-total", "0.15", "--max-t", "9"],
        [*EVAL, "--budget-per-run", "0.15", "--max-total", "0.15", "--budget", "9"],
        [*JUDGE, "--max-total", "0.1", "--max", "9"],
        [*EVAL, "--budget-per-run", "0.1", "--max-total", "0.1", "--allow"],
        [*EVAL, "--budget-per-run", "0.1", "--max-total", "0.1", "--allow-test"],
    ],
)
def test_abbreviation_bypass_refused(tmp_path: Path, command: list[str]) -> None:
    code, out, _, ran = _call(tmp_path, command=command)
    assert code != 0 and out[0].startswith("Refused") and not ran


def test_store_true_flag_does_not_eat_budget(tmp_path: Path) -> None:
    cmd = [*EVAL, "--dry-run", "--budget-per-run", "0.1", "--max-total", "0.1"]
    code, _, _, ran = _call(tmp_path, command=cmd, usage=Usage(_u(), _u(18.3)))
    assert code == 0 and ran
    cmd = [*EVAL, "--max-total", "0.1", "--dry-run", "--budget-per-run", "9"]
    code, _, _, ran = _call(tmp_path, command=cmd)
    assert code != 0 and not ran


@pytest.mark.parametrize("bad", ["nan", "inf", "-1", "0"])
def test_nonfinite_or_nonpositive_budget_refused(tmp_path: Path, bad: str) -> None:
    code, out, _, ran = _call(tmp_path, command=[*E2E[:-1], bad])
    assert code != 0 and out[0].startswith("Refused") and "Traceback" not in out[0] and not ran


def test_nan_cap_per_run_refused(tmp_path: Path) -> None:
    code, out, _, ran = _call(tmp_path, cap="nan")
    assert code != 0 and out[0].startswith("Refused") and not ran


def test_symlink_to_test_set_refused(tmp_path: Path) -> None:
    target = tmp_path / "benchmarks" / "novelty"
    target.mkdir(parents=True)
    real = target / "test.yaml"
    real.write_text("x: 1\n")
    link = tmp_path / "innocent.yaml"
    link.symlink_to(real)
    cmd = [*EVAL, "--budget-per-run", "0.1", "--max-total", "0.1", "--benchmark", str(link)]
    code, out, _, ran = _call(tmp_path, command=cmd)
    assert code != 0 and "Test-set" in out[0] and not ran


def test_lock_held_refuses_and_is_released(tmp_path: Path) -> None:
    led = _ledger(tmp_path)
    lock = Path(str(led) + ".lock")
    lock.write_text("")
    code, out, _, ran = _call(tmp_path, ledger=led)
    assert code != 0 and "holds" in out[0] and not ran and lock.exists()
    lock.unlink()
    code, _, _, ran = _call(tmp_path, ledger=led, usage=Usage(_u(), _u(18.3)))
    assert code == 0 and ran and not lock.exists()


def test_lock_released_after_crash(tmp_path: Path) -> None:
    led = _ledger(tmp_path)

    def boom(argv: list[str]) -> int:
        raise RuntimeError("x")

    with pytest.raises(RuntimeError):
        _call(tmp_path, ledger=led, usage=Usage(_u(), _u(18.3)), runner=boom)
    assert not Path(str(led) + ".lock").exists()


def test_dry_run_takes_no_lock(tmp_path: Path) -> None:
    led = _ledger(tmp_path)
    Path(str(led) + ".lock").write_text("")
    code, _, _, _ = _call(tmp_path, ledger=led, extra=["--dry-run"])
    assert code == 0


def test_complete_failure_is_friendly_and_row_stays_pending(tmp_path: Path) -> None:
    led = _ledger(tmp_path)

    def tamper(argv: list[str]) -> int:
        led.write_text(HEADER + BACKFILL + "\n")  # pending row removed during the run
        return 0

    code, out, _, _ = _call(tmp_path, ledger=led, usage=Usage(_u(), _u(18.3)), runner=tamper)
    assert code == 0 and any("Complete it by hand" in o for o in out)
