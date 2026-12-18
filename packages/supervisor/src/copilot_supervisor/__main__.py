"""Ask the copilot from a terminal (the web UI arrives in COP-5).

Needs COP_GEMINI_API_KEY, COP_INTERNAL_TOKEN and the two MCP servers running.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import uuid
from pathlib import Path
from typing import Any, get_args

from copilot_llm import GeminiClient
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from copilot_supervisor.graph import Settings, Strategy, build_graph
from copilot_supervisor.run import run_question
from copilot_supervisor.tools import McpTools


def ask_in_terminal(request: dict[str, Any]) -> bool:
    print(f"\nApproval needed: {request['detail']}")
    return input("Approve? [y/N] ").strip().lower() == "y"


async def main() -> None:
    parser = argparse.ArgumentParser(prog="copilot_supervisor")
    parser.add_argument("question", nargs="?", help="omit with --resume")
    parser.add_argument("--resume", metavar="RUN_ID")
    parser.add_argument("--strategy", choices=list(get_args(Strategy)), default="s4")
    args = parser.parse_args()
    if (args.question is None) == (args.resume is None):
        parser.error("give a question or --resume RUN_ID")
    run_id = args.resume or uuid.uuid4().hex[:12]
    llm = GeminiClient(os.environ.get("COP_GEMINI_API_KEY"), cache_dir=Path("var/llm"))
    tools = McpTools(
        os.environ.get("MCP_SQL_URL", "http://127.0.0.1:8101/mcp"),
        os.environ.get("MCP_DOCS_URL", "http://127.0.0.1:8102/mcp"),
        os.environ.get("COP_INTERNAL_TOKEN"),
    )
    Path("var").mkdir(exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string("var/checkpoints.sqlite") as saver:
        settings = Settings(Path("data/olist.duckdb"), strategy=args.strategy, summarize_data=True)
        graph = build_graph(llm, tools, settings, saver)
        print(f"run {run_id}")
        out = await run_question(graph, run_id, args.question, ask_in_terminal)
    shown = ("status", "answer", "citations", "final_sql", "result", "error")
    print(json.dumps({k: out[k] for k in shown if k in out}, indent=2, ensure_ascii=False))


asyncio.run(main())
