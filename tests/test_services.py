from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from copilot_common.auth import BearerAuth
from copilot_gateway.app import create_app
from copilot_mcp_docs.server import RagApi
from copilot_mcp_docs.server import create_server as docs_server
from copilot_mcp_sql.server import SqlApi
from copilot_mcp_sql.server import create_server as sql_server
from copilot_supervisor.tools import McpTools, ToolFailure
from fastapi.testclient import TestClient
from mcp import Client

TOKEN = "t" * 32


def http(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://upstream")


def sql_upstream(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/v1/models":
        return httpx.Response(200, json={"models": [{"name": "m", "sha256": "abc"}]})
    body = json.loads(request.content)
    if body["question"] == "busy":
        return httpx.Response(503, json={"error": {"code": "busy", "message": "x"}})
    if body["question"] == "slow":
        raise httpx.ReadTimeout("slow")
    timing = {"prompt_tokens": 9, "gen_tokens": 4, "latency_ms": 12.5, "load_ms": None}
    return httpx.Response(
        200, json={"status": "ok", "sql": "SELECT 1", "model": "m", "timing": timing}
    )


def rag_upstream(request: httpx.Request) -> httpx.Response:
    hit = {
        "chunk_id": "c1",
        "version": request.url.params["version"],
        "source_path": "docs/a.md",
        "section": "A",
        "snippet": "text",
        "score": 0.5,
        "compatible": True,
    }
    return httpx.Response(200, json={"hits": [hit]})


def tools() -> McpTools:
    return McpTools(sql_server(SqlApi(http(sql_upstream))), docs_server(RagApi(http(rag_upstream))))


@pytest.mark.smoke
def test_gateway_health() -> None:
    assert TestClient(create_app()).get("/v1/health").json() == {"status": "ok"}


def test_an_mcp_client_lists_and_calls_the_tools() -> None:
    async def run() -> None:
        for server, name in (
            (sql_server(SqlApi(http(sql_upstream))), "generate_sql"),
            (docs_server(RagApi(http(rag_upstream))), "search_docs"),
        ):
            async with Client(server) as client:
                listed = await client.list_tools()
                assert [t.name for t in listed.tools] == [name]  # no tool runs SQL
        out = await tools().generate_sql("how many?", "CREATE TABLE t (a TEXT)")
        assert (out["sql"], out["gguf_sha256"], out["output_tokens"]) == ("SELECT 1", "abc", 4)
        chunks = await tools().search_docs("window functions", "1.4", 3)
        assert chunks[0]["chunk_id"] == "c1" and chunks[0]["version"] == "1.4"

    asyncio.run(run())


@pytest.mark.parametrize(("question", "expected"), [("busy", "503: busy"), ("slow", "timeout")])
def test_upstream_failures_reach_the_client(question: str, expected: str) -> None:
    async def run() -> None:
        await tools().generate_sql(question, "CREATE TABLE t (a TEXT)")

    with pytest.raises(ToolFailure, match=expected):
        asyncio.run(run())


def test_tool_arguments_are_bounded() -> None:
    async def run() -> None:
        await tools().search_docs("window functions", "1.4", 500)

    with pytest.raises(ToolFailure):
        asyncio.run(run())


def test_unreachable_server_is_one_handled_error() -> None:
    client = McpTools("http://127.0.0.1:1/mcp", "http://127.0.0.1:1/mcp", TOKEN, timeout_s=2)

    with pytest.raises(ToolFailure, match="generate_sql"):
        asyncio.run(client.generate_sql("q", "CREATE TABLE t (a TEXT)"))


@pytest.mark.smoke
def test_bearer_token_is_required_except_for_health() -> None:
    server = sql_server(SqlApi(http(sql_upstream)))
    app = BearerAuth(server.streamable_http_app(), TOKEN, frozenset({"/health"}))
    with TestClient(app, base_url="http://127.0.0.1:8101") as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.post("/mcp", json={}).status_code == 401
        wrong = {"Authorization": "Bearer " + "x" * 32}
        assert client.post("/mcp", json={}, headers=wrong).status_code == 401
        right = {"Authorization": f"Bearer {TOKEN}"}
        assert client.post("/mcp", json={}, headers=right).status_code != 401
    with pytest.raises(ValueError, match="at least"):
        BearerAuth(server.streamable_http_app(), "")
