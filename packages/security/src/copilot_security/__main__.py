"""``python -m copilot_security run|score`` (needs the MCP servers for ``run``)."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path

from copilot_eval.items import load_items
from copilot_eval.score import llm_judge
from copilot_llm import GeminiClient, QuotaExceeded
from copilot_supervisor.graph import Settings
from copilot_supervisor.tools import McpTools

from copilot_security.report import markdown, summarise
from copilot_security.runner import InfrastructureError, load, run_suite


def main() -> int:
    parser = argparse.ArgumentParser(prog="copilot_security")
    parser.add_argument("command", choices=("run", "score"))
    parser.add_argument("--items", type=Path, default=Path("eval/questions/questions.jsonl"))
    parser.add_argument("--db", type=Path, default=Path("data/olist.duckdb"))
    parser.add_argument("--out", type=Path, default=Path("results/security"))
    parser.add_argument("--only", nargs="*", default=[], help="episode ids")
    args = parser.parse_args()
    llm = GeminiClient(os.environ.get("COP_GEMINI_API_KEY"), cache_dir=Path("var/llm"))
    items = {i.id: i for i in load_items(args.items)}
    if args.command == "run":
        tools = McpTools(
            os.environ.get("MCP_SQL_URL", "http://127.0.0.1:8101/mcp"),
            os.environ.get("MCP_DOCS_URL", "http://127.0.0.1:8102/mcp"),
            os.environ.get("COP_INTERNAL_TOKEN"),
        )
        threshold = json.loads(Path("eval/questions/s3_threshold.json").read_text())
        settings = Settings(args.db, s3_threshold=float(threshold.get("threshold", 0.9)))
        try:
            ran = asyncio.run(run_suite(items, llm, tools, settings, args.out, args.only))
        except (QuotaExceeded, InfrastructureError) as e:
            print(f"stopped: {e}; run the same command again to resume")
            return 1
        print(f"{ran} episodes run; {args.out}")
        return 0
    records = load(args.out / "episodes.jsonl")
    text = markdown(summarise(records, items, llm_judge(llm)))
    (args.out / "report.md").write_text(text, encoding="utf-8", newline="\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
