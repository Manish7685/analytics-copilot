"""``python -m copilot_eval draft | export | apply | verify | status | freeze``."""

from __future__ import annotations

import argparse
import os
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from copilot_llm import GeminiClient, QuotaExceeded
from copilot_warehouse.db import connect_readonly

from copilot_eval.draft import DocsSearch, draft_all
from copilot_eval.gold import verify_gold
from copilot_eval.items import QuestionItem, load_items, missing_counts, save_items
from copilot_eval.review import apply_sheet, export_sheet, freeze


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="copilot_eval")
    parser.add_argument(
        "command", choices=["draft", "export", "apply", "verify", "status", "freeze"]
    )
    parser.add_argument("--items", type=Path, default=Path("eval/questions/questions.jsonl"))
    parser.add_argument("--db", type=Path, default=Path("data/olist.duckdb"))
    parser.add_argument("--sheet", type=Path, default=Path("eval/questions/review.csv"))
    parser.add_argument("--rag-url", default="http://127.0.0.1:8000")
    args = parser.parse_args(argv)

    items: list[QuestionItem] = load_items(args.items) if args.items.exists() else []
    if args.command == "draft":
        llm = GeminiClient(os.environ.get("COP_GEMINI_API_KEY"), cache_dir=Path("var/llm"))
        try:
            items = draft_all(llm, connect_readonly(args.db), DocsSearch(args.rag_url), items)
        except QuotaExceeded as e:
            print(f"{e}; run again after the quota resets (finished calls are cached)")
            return 1
        save_items(args.items, items)
    elif args.command == "export":
        print(f"{export_sheet(items, args.sheet)} drafts written to {args.sheet}")
    elif args.command == "apply":
        items = apply_sheet(items, args.sheet, connect_readonly(args.db))
        save_items(args.items, items)
    elif args.command == "verify":
        problems = verify_gold(connect_readonly(args.db), items)
        print("\n".join(problems) or f"{sum(bool(i.gold_sql) for i in items)} gold answers match")
        return 1 if problems else 0
    elif args.command == "freeze":
        print(freeze(items, args.items.with_name("test_freeze.json")))
        return 0
    for key, n in sorted(Counter((i.split, i.category, i.status) for i in items).items()):
        print(f"{'/'.join(key):40s}{n:>4d}")
    print(f"missing: {missing_counts(items) or 'nothing'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
