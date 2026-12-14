"""The supervisor's two tools, reached only through MCP."""

from __future__ import annotations

from typing import Any, Protocol

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


class ToolFailure(RuntimeError):
    pass


class Tools(Protocol):
    async def generate_sql(self, question: str, schema_ddl: str) -> dict[str, Any]: ...

    async def search_docs(self, query: str, version: str, k: int) -> list[dict[str, Any]]: ...


class McpTools:
    """``sql`` and ``docs`` are MCP server URLs (or server objects, in tests)."""

    def __init__(self, sql: Any, docs: Any, token: str | None = None, timeout_s: float = 200):
        self.servers = {"generate_sql": sql, "search_docs": docs}
        self.token = token
        self.timeout_s = timeout_s

    async def _call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        server = self.servers[tool]
        try:
            if isinstance(server, str):
                headers = {"Authorization": f"Bearer {self.token}"}
                async with httpx2.AsyncClient(headers=headers, timeout=self.timeout_s) as http:
                    transport = streamable_http_client(server, http_client=http)
                    async with Client(transport) as client:
                        result = await client.call_tool(tool, arguments)
            else:
                async with Client(server) as client:
                    result = await client.call_tool(tool, arguments)
        except Exception as e:  # any transport or protocol failure becomes one handled error
            raise ToolFailure(f"{tool}: {type(e).__name__}") from e
        if result.is_error or result.structured_content is None:
            text = " ".join(getattr(c, "text", "") for c in result.content)
            raise ToolFailure(f"{tool}: {text[:200]}")
        content: dict[str, Any] = result.structured_content
        return content

    async def generate_sql(self, question: str, schema_ddl: str) -> dict[str, Any]:
        return await self._call("generate_sql", {"question": question, "schema_ddl": schema_ddl})

    async def search_docs(self, query: str, version: str, k: int) -> list[dict[str, Any]]:
        out = await self._call("search_docs", {"query": query, "version": version, "k": k})
        chunks: list[dict[str, Any]] = out["chunks"]
        return chunks
