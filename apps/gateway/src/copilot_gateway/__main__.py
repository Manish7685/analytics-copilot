"""Serve the gateway, configured from the environment.

``COP_JWT_SECRET`` and ``COP_DEMO_PASSWORD`` enable login. Questions also need
``COP_GEMINI_API_KEY``, ``COP_INTERNAL_TOKEN``, the warehouse and the two MCP servers; without them
the health route still answers, so the empty stack can start.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import get_args

import uvicorn
from copilot_llm import GeminiClient
from copilot_supervisor.graph import Settings, Strategy, build_graph
from copilot_supervisor.tools import McpTools
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from copilot_gateway.app import Backend, create_app
from copilot_gateway.runs import RunService
from copilot_gateway.security import AuthConfig

log = logging.getLogger("copilot_gateway")


def auth_from(env: Mapping[str, str]) -> AuthConfig | None:
    secret, password = env.get("COP_JWT_SECRET", ""), env.get("COP_DEMO_PASSWORD", "")
    if not secret and not password:
        return None
    return AuthConfig(secret, password)  # a weak or half-set pair stops the start


def backend_from(env: Mapping[str, str]) -> Backend | None:
    key, token = env.get("COP_GEMINI_API_KEY", ""), env.get("COP_INTERNAL_TOKEN", "")
    db = Path(env.get("COP_DB", "data/olist.duckdb"))
    if not (key and token and db.is_file()):
        return None
    var = Path(env.get("COP_VAR", "var"))
    threshold_file = Path(env.get("COP_S3_THRESHOLD_FILE", "eval/questions/s3_threshold.json"))
    threshold = (
        float(json.loads(threshold_file.read_text(encoding="utf-8"))["threshold"])
        if threshold_file.is_file()
        else 0.5
    )

    @asynccontextmanager
    async def backend() -> AsyncIterator[RunService]:
        var.mkdir(parents=True, exist_ok=True)
        llm = GeminiClient(key, cache_dir=var / "llm")
        tools = McpTools(
            env.get("MCP_SQL_URL", "http://127.0.0.1:8101/mcp"),
            env.get("MCP_DOCS_URL", "http://127.0.0.1:8102/mcp"),
            token,
        )
        async with AsyncSqliteSaver.from_conn_string(str(var / "checkpoints.sqlite")) as saver:
            service = RunService(
                {
                    s: build_graph(
                        llm,
                        tools,
                        Settings(db, strategy=s, s3_threshold=threshold, summarize_data=True),
                        saver,
                    )
                    for s in get_args(Strategy)
                }
            )
            try:
                yield service
            finally:
                await service.close()

    return backend()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    auth, backend = auth_from(os.environ), backend_from(os.environ)
    if auth is None or backend is None:
        log.warning("not fully configured: only /v1/health will answer questions")
    uvicorn.run(
        create_app(auth, backend),
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8080")),
    )


main()
