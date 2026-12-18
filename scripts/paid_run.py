"""Guarded wrapper for paid runs (docs/autonomy.md section 5, B2 to B6).

    uv run python scripts/paid_run.py --question "..." --stop "..." --runs 1 \
        --cap-per-run 0.15 [--dry-run] -- uv run python scripts/run_planner_e2e.py \
        --idea-id dev-01 --budget 0.15

Pre-checks (billed dollars, all before anything is written or run):
worst case = runs x cap-per-run; cap-per-run <= planner.run_budget_usd; the command's own budget
flag present and within the cap; day sum (Europe/Berlin) + worst case <= $0.50; total + worst
case <= $3.00; limit_remaining - worst case >= $2.50; usage moved by more than $0.05 since the
last ledger "usage after" -> refuse (B6). The ledger row is written before the command starts
and completed afterwards, also on failure or Ctrl-C. Test-set paths are refused (B7). The key
is never printed or logged; only usage numbers are shown. Only the orchestrator starts paid
runs (B8).
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import importlib.util
import io
import logging
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

logger = logging.getLogger("paid_run")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LEDGER_PATH = PROJECT_ROOT / "docs" / "orchestrator" / "paid-ledger.md"
TZ = ZoneInfo("Europe/Berlin")

DAY_CAP = Decimal("0.50")
TOTAL_CAP = Decimal("3.00")
RESERVE = Decimal("2.50")
UNEXPLAINED = Decimal("0.05")

# script -> flag that carries the per-run (or, for replay_judge / run_deepeval, whole-run)
# budget.
ALLOWED_SCRIPTS: dict[str, str] = {
    "scripts/run_planner_e2e.py": "--budget",
    "scripts/run_eval.py": "--budget-per-run",
    "scripts/replay_judge.py": "--max-total",
    # Chris 2026-12-18. Needs the eval group: start the wrapper with `uv run --group eval`.
    "scripts/run_deepeval.py": "--max-total",
}
# Extra flags whose value is a total over the whole command and must fit the worst case too.
TOTAL_FLAGS = {"--max-total"}
LAUNCHERS = {"uv", "run", "python", "python3"}
TEST_SET_MARKERS = ("planted_o3_heldout",)
HEADER = (
    "| date | command | question | stop criterion | usage before | usage after | billed "
    "| day sum | total |"
)
PENDING = "pending"
UNKNOWN = "unknown"

UsageFn = Callable[[], dict[str, Any]]
Runner = Callable[[list[str]], int]


class Refusal(Exception):
    """A pre-check failed; the message is the friendly one-line reason."""


def _dec(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except InvalidOperation:
        raise Refusal(f"Not a number: {value!r}.") from None


def _fmt(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.0001'))}"


def _clean(text: str) -> str:
    return " ".join(text.replace("|", "/").split())


# --- ledger -----------------------------------------------------------------------------


def _split_row(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_ledger(text: str) -> list[dict[str, str]]:
    """Table rows as dicts keyed by column name; the header and separator are skipped."""
    rows: list[dict[str, str]] = []
    cols: list[str] | None = None
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = _split_row(line)
        if cols is None:
            cols = cells
            continue
        if set("".join(cells)) <= set("-: "):
            continue
        if len(cells) != len(cols):
            continue
        rows.append(dict(zip(cols, cells, strict=True)))
    return rows


def _num(cell: str) -> Decimal | None:
    try:
        return Decimal(cell)
    except InvalidOperation:
        return None


def ledger_state(rows: list[dict[str, str]], today: dt.date) -> tuple[Decimal, Decimal, Decimal]:
    """(day_sum, total, last_usage_after) recomputed from the billed column. Raises Refusal on
    an incomplete row (pending or unknown): the spend of that run is not known."""
    day = Decimal(0)
    total = Decimal(0)
    last_after: Decimal | None = None
    for row in rows:
        billed = _num(row["billed"])
        if billed is None:
            raise Refusal(
                f"Ledger row of {row['date']} is incomplete (billed: {row['billed']}). "
                "Complete it by hand from scripts/openrouter_usage.py before the next paid run."
            )
        total += billed
        if row["date"] == today.isoformat():
            day += billed
        after = _num(row["usage after"])
        if after is not None:
            last_after = after
    if last_after is None:
        raise Refusal("Ledger has no row with a usage after value; cannot check for stray spend.")
    return day, total, last_after


def _render(cells: Sequence[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def _append_row(path: Path, row: str) -> None:
    text = path.read_text(encoding="utf-8")
    lines = text.split("\n")
    last = max(i for i, ln in enumerate(lines) if ln.startswith("|"))
    lines.insert(last + 1, row)
    _write(path, "\n".join(lines))


def _replace_row(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if old not in text.split("\n"):
        raise Refusal("The pending ledger row was changed during the run; complete it by hand.")
    lines = [new if ln == old else ln for ln in text.split("\n")]
    _write(path, "\n".join(lines))


def _write(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


# --- command checks ---------------------------------------------------------------------


def _norm_script(token: str) -> str:
    p = Path(token)
    if p.is_absolute():
        try:
            p = p.resolve().relative_to(PROJECT_ROOT)
        except ValueError:
            return token
    return os.path.normpath(p.as_posix())


def _is_test_set(arg: str) -> bool:
    low = arg.replace("\\", "/").lower()
    if any(m in low for m in TEST_SET_MARKERS):
        return True
    value = low.split("=", 1)[1] if low.startswith("--") and "=" in low else low
    name = value.rsplit("/", 1)[-1]
    return (name.startswith("test") and name.endswith((".yaml", ".yml"))) or (
        "benchmarks/novelty/test" in value
    )


def _looks_test_set(value: str) -> bool:
    """Name check on the raw value and, for existing paths, on the resolved target (symlinks).
    A renamed copy of the test set cannot be detected."""
    if _is_test_set(value):
        return True
    try:
        resolved = (PROJECT_ROOT / value).resolve()
    except (OSError, ValueError, RuntimeError):
        return False
    return resolved.exists() and _is_test_set(resolved.as_posix())


def _script_parser(script: str) -> argparse.ArgumentParser:
    """The target script's own parser, so abbreviations and store_true flags are read exactly
    as the script will read them. The script is imported, not run."""
    path = PROJECT_ROOT / script
    spec = importlib.util.spec_from_file_location(f"paid_target_{path.stem}", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    sys.modules[spec.name] = mod  # dataclasses in the target resolve their module through it
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(str(path.parent))
        sys.modules.pop(spec.name, None)
    return mod.build_parser()


def _parse_target(script: str, args: list[str]) -> dict[str, Any]:
    parser = _script_parser(script)
    sink = io.StringIO()
    try:
        with contextlib.redirect_stderr(sink), contextlib.redirect_stdout(sink):
            ns = parser.parse_args(args)
    except SystemExit:
        raise Refusal("The command's arguments do not parse for that script.") from None
    return vars(ns)


def _walk(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [x for v in value for x in _walk(v)]
    if isinstance(value, (str, Path)):
        return [str(value)]
    return []


def _finite_decimal(name: str, raw: Any) -> Decimal:
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        raise Refusal(f"{name} is not a number: {raw!r}.") from None
    if not value.is_finite():
        raise Refusal(f"{name} must be a finite number, got {raw!r}.")
    return value


def check_command(command: list[str], cap: Decimal, worst: Decimal) -> list[str]:
    """Validate the allow-list, the test-set rule and the budget flag; return the argv to run."""
    if not command:
        raise Refusal("No command given after `--`.")
    idx = next((i for i, t in enumerate(command) if t.endswith(".py")), None)
    if idx is None or not set(command[:idx]) <= LAUNCHERS:
        raise Refusal("Command must be `[uv run python] scripts/<allowed script>.py ...`.")
    script = _norm_script(command[idx])
    if script not in ALLOWED_SCRIPTS:
        allowed = ", ".join(sorted(ALLOWED_SCRIPTS))
        raise Refusal(f"Script {command[idx]} is not on the paid-run allow-list ({allowed}).")
    args = command[idx + 1 :]
    refused = "Test-set paths and --allow-test-set are refused (B7)."
    if any(_is_test_set(a) for a in args):
        raise Refusal(refused)
    parsed = _parse_target(script, args)
    if parsed.get("allow_test_set"):
        raise Refusal(refused)
    for value in parsed.values():
        if any(_looks_test_set(v) for v in _walk(value)):
            raise Refusal(refused)
    flag = ALLOWED_SCRIPTS[script]
    dest = flag.lstrip("-").replace("-", "_")
    if parsed.get(dest) is None:
        raise Refusal(f"The command must carry its own budget flag {flag} (<= cap-per-run).")
    limits = {flag: (dest, worst if flag in TOTAL_FLAGS else cap)}
    for f in TOTAL_FLAGS:
        d = f.lstrip("-").replace("-", "_")
        if parsed.get(d) is not None:
            limits[f] = (d, worst)
    for name, (d, limit) in limits.items():
        value = _finite_decimal(name, parsed[d])
        if value <= 0 or value > limit:
            raise Refusal(f"{name} {parsed[d]} must be > 0 and <= {limit}.")
    return [*command[:idx], script, *args] if command[:idx] else [sys.executable, script, *args]


# --- defaults for the real world --------------------------------------------------------


def _load_usage_module() -> Any:
    path = Path(__file__).resolve().parent / "openrouter_usage.py"
    spec = importlib.util.spec_from_file_location("openrouter_usage", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("openrouter_usage", mod)
    spec.loader.exec_module(mod)
    return mod


def default_usage() -> dict[str, Any]:
    """Reuse fetch_usage from scripts/openrouter_usage.py; the key stays inside it."""
    from mlsec_planner.config import get_settings

    mod = _load_usage_module()
    secret = get_settings().openrouter_api_key
    if secret is None or not secret.get_secret_value():
        raise Refusal("OPENROUTER_API_KEY is not set (see .env.example).")
    try:
        return mod.fetch_usage(secret.get_secret_value())
    except mod.UsageError as exc:
        raise Refusal(f"Usage check failed: {exc}") from None


def default_run_budget() -> Decimal:
    from mlsec_planner.config import get_settings

    return Decimal(str(get_settings().planner.run_budget_usd))


def default_runner(argv: list[str]) -> int:
    return subprocess.run(argv, cwd=PROJECT_ROOT, check=False).returncode


# --- main -------------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--question", required=True, help="question this run answers")
    p.add_argument("--stop", required=True, help="stop criterion")
    p.add_argument("--runs", type=int, required=True, help="number of runs the command makes")
    p.add_argument("--cap-per-run", type=str, required=True, help="USD per run")
    p.add_argument("--dry-run", action="store_true", help="checks only; no ledger, no command")
    p.add_argument("command", nargs=argparse.REMAINDER, help="-- <allowed paid script ...>")
    return p


def _usage_numbers(info: dict[str, Any]) -> tuple[Decimal, Decimal | None]:
    usage = _dec(info["usage"])
    if info.get("limit_remaining") is not None:
        return usage, _dec(info["limit_remaining"])
    if info.get("limit") is not None:
        return usage, _dec(info["limit"]) - usage
    return usage, None


def run(
    argv: Sequence[str],
    *,
    usage_fn: UsageFn | None = None,
    ledger_path: Path = LEDGER_PATH,
    now: Callable[[], dt.datetime] | None = None,
    runner: Runner = default_runner,
    run_budget: Decimal | None = None,
    out: Callable[[str], None] = print,
) -> int:
    args = build_parser().parse_args(list(argv))
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    clock = now or (lambda: dt.datetime.now(TZ))
    today = clock().astimezone(TZ).date()
    lock = ledger_path.with_suffix(ledger_path.suffix + ".lock")
    locked = False
    try:
        if not args.dry_run:
            _acquire(lock)
            locked = True
        return _run_locked(args, command, today, usage_fn, ledger_path, runner, run_budget, out)
    except Refusal as exc:
        out(f"Refused: {exc}")
        return 2
    finally:
        if locked:
            with contextlib.suppress(OSError):
                lock.unlink()


def _acquire(lock: Path) -> None:
    """O_EXCL lockfile next to the ledger: a second wrapper (or a stale lock after a crash)
    refuses instead of interleaving ledger rows."""
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise Refusal(
            f"Another paid run holds {lock.name}. If none is running (crash), delete it by "
            "hand after checking the ledger."
        ) from None
    os.close(fd)


def _run_locked(
    args: argparse.Namespace,
    command: list[str],
    today: dt.date,
    usage_fn: UsageFn | None,
    ledger_path: Path,
    runner: Runner,
    run_budget: Decimal | None,
    out: Callable[[str], None],
) -> int:
    before, row_cells, worst = _prechecks(args, command, usage_fn, ledger_path, today, run_budget)
    argv_run, state = row_cells
    row = _render(
        [
            today.isoformat(),
            _clean(" ".join(command)),
            _clean(args.question),
            _clean(args.stop),
            _fmt(before),
            PENDING,
            PENDING,
            PENDING,
            PENDING,
        ]
    )
    if args.dry_run:
        out(
            f"Dry run OK (worst case ${_fmt(worst)}, day sum ${_fmt(state[0])}, "
            f"total ${_fmt(state[1])}). Would write:\n{row}\nand run: {' '.join(argv_run)}"
        )
        return 0
    _append_row(ledger_path, row)
    code = 130
    try:
        code = runner(argv_run)
    except KeyboardInterrupt:
        out("Interrupted; completing the ledger row.")
    finally:
        _complete(row, before, state, worst, usage_fn or default_usage, ledger_path, out)
    return code


def _prechecks(
    args: argparse.Namespace,
    command: list[str],
    usage_fn: UsageFn | None,
    ledger_path: Path,
    today: dt.date,
    run_budget: Decimal | None,
) -> tuple[Decimal, tuple[list[str], tuple[Decimal, Decimal, Decimal]], Decimal]:
    if args.runs < 1:
        raise Refusal("--runs must be at least 1.")
    cap = _finite_decimal("--cap-per-run", args.cap_per_run)
    if cap <= 0:
        raise Refusal("--cap-per-run must be positive.")
    limit = run_budget if run_budget is not None else default_run_budget()
    if cap > limit:
        raise Refusal(f"--cap-per-run {cap} is above planner.run_budget_usd {limit}.")
    worst = cap * args.runs
    argv_run = check_command(command, cap, worst)
    info = (usage_fn or default_usage)()
    usage, remaining = _usage_numbers(info)
    rows = parse_ledger(ledger_path.read_text(encoding="utf-8"))
    day, total, last_after = ledger_state(rows, today)
    if abs(usage - last_after) > UNEXPLAINED:
        raise Refusal(
            f"Unexplained spend: usage {_fmt(usage)} vs ledger {_fmt(last_after)} "
            f"(moved {_fmt(usage - last_after)} outside the ledger). "
            "Stop all paid runs and report."
        )
    if day + worst > DAY_CAP:
        raise Refusal(f"Day cap: day sum {_fmt(day)} + worst case {_fmt(worst)} > {DAY_CAP}.")
    if total + worst > TOTAL_CAP:
        raise Refusal(f"Total cap: total {_fmt(total)} + worst case {_fmt(worst)} > {TOTAL_CAP}.")
    if remaining is None:
        raise Refusal("OpenRouter reports no remaining credit; cannot check the reserve.")
    if remaining - worst < RESERVE:
        raise Refusal(
            f"Reserve: remaining {_fmt(remaining)} - worst case {_fmt(worst)} < {RESERVE}."
        )
    return usage, (argv_run, (day, total, last_after)), worst


def _complete(
    row: str,
    before: Decimal,
    state: tuple[Decimal, Decimal, Decimal],
    worst: Decimal,
    usage_fn: UsageFn,
    ledger_path: Path,
    out: Callable[[str], None],
) -> None:
    """Close the pending row. Fails closed: if this cannot finish (for example a second
    Ctrl-C while it runs) the row stays "pending" and the next run refuses until Chris
    completes it by hand from scripts/openrouter_usage.py."""
    day, total, _ = state
    base = _split_row(row)[:5]
    try:
        after, _rem = _usage_numbers(usage_fn())
    except Exception as exc:  # any failure must still close the row
        logger.warning("usage after the run unreadable: %s", type(exc).__name__)
        cells = [*base, UNKNOWN, UNKNOWN, UNKNOWN, UNKNOWN]
        out("Usage after the run could not be read: ledger row marked 'usage after: unknown'.")
    else:
        billed = after - before
        cells = [*base, _fmt(after), _fmt(billed), _fmt(day + billed), _fmt(total + billed)]
        out(f"Billed ${_fmt(billed)} (worst case ${_fmt(worst)}).")
        if billed > worst:
            out("Warning: billed exceeds the worst case; report to Chris.")
    try:
        _replace_row(ledger_path, row, _render(cells))
    except (Refusal, OSError) as exc:
        out(f"Could not complete the ledger row ({exc}). Complete it by hand: {_render(cells)}")


def main(argv: Sequence[str] | None = None) -> int:
    return run(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
