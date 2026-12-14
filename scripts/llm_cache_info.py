"""Read-only overview of the LLM record/replay store (demo mode). Free: no network, no key.

    uv run python scripts/llm_cache_info.py [--db data/cache/llm_replay.sqlite3]

Prints entries and recorded usage per model and role, and the total. Never prints prompt
text, responses or request keys (the store holds none of the request text anyway).
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from mlsec_planner.config import Settings
from mlsec_planner.llm_replay import STORE_FILE, ReplayEntry, ReplayStore


def render(entries: Sequence[ReplayEntry]) -> str:
    groups: dict[tuple[str, str], list[ReplayEntry]] = defaultdict(list)
    for e in entries:
        groups[(e.model, e.role or "-")].append(e)
    lines = [
        "model | role | entries | input tokens | output tokens | total tokens",
        "--- | --- | --- | --- | --- | ---",
    ]
    for (model, role), rows in sorted(groups.items()):
        lines.append(
            f"{model} | {role} | {len(rows)} | {sum(r.input_tokens for r in rows)} | "
            f"{sum(r.output_tokens for r in rows)} | {sum(r.total_tokens for r in rows)}"
        )
    lines.append(
        f"TOTAL | | {len(entries)} | {sum(e.input_tokens for e in entries)} | "
        f"{sum(e.output_tokens for e in entries)} | {sum(e.total_tokens for e in entries)}"
    )
    if entries:
        lines.append(f"recorded {entries[0].created_at} to {max(e.created_at for e in entries)}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--db", type=Path, default=None, help="default: paths.cache_dir/" + STORE_FILE
    )
    args = parser.parse_args(argv)
    db = args.db or Settings().paths.resolve().cache_dir / STORE_FILE  # type: ignore[call-arg]
    if not db.exists():
        print(f"no LLM replay store at {db}")
        return 1
    print(render(ReplayStore(db).entries()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
