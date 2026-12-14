"""``python -m copilot_warehouse build`` downloads Olist (if needed) and builds the warehouse."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from copilot_warehouse.load import build, fetch
from copilot_warehouse.schema import prompt_ddl


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="copilot_warehouse")
    parser.add_argument("command", choices=["build", "schema"])
    parser.add_argument("--archive", type=Path, default=Path("data/olist.zip"))
    parser.add_argument("--db", type=Path, default=Path("data/olist.duckdb"))
    args = parser.parse_args(argv)
    if args.command == "schema":
        print(prompt_ddl())
        return 0
    counts = build(fetch(args.archive), args.db)
    for table, rows in counts.items():
        print(f"{table:32s}{rows:>10,}")
    print(f"built {args.db}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
