"""MCP server B: DuckDB documentation retrieval by the released RAG service (contract I2)."""

from __future__ import annotations

from typing import Annotated

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


class Chunk(BaseModel):
    chunk_id: str
    version: str
    source_path: str
    section: str
    snippet: str
    score: float


class SearchResult(BaseModel):
    chunks: list[Chunk]


class RagApi:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def search(self, query: str, version: str, k: int) -> SearchResult:
        try:
            response = await self.client.get(
                "/search", params={"q": query, "version": version, "k": k}
            )
            if response.status_code != 200:
                raise ToolError(f"rag_api {response.status_code}")
            hits = response.json()["hits"]
            return SearchResult(
                chunks=[Chunk(**{name: hit[name] for name in Chunk.model_fields}) for hit in hits]
            )
        except httpx.TimeoutException:
            raise ToolError("rag_api timeout") from None
        except (httpx.HTTPError, ValueError, KeyError):
            raise ToolError("rag_api unavailable or gave an unreadable answer") from None


def create_server(api: RagApi) -> MCPServer:
    server = MCPServer("copilot-docs")

    @server.tool()
    async def search_docs(
        query: Annotated[str, Field(min_length=2, max_length=500)],
        version: str = "1.4",
        k: Annotated[int, Field(ge=1, le=20)] = 5,
    ) -> SearchResult:
        """Search the DuckDB documentation of one version; returns the best passages."""
        return await api.search(query, version, k)

    @server.custom_route("/health", methods=["GET"])  # type: ignore[untyped-decorator]
    async def health(_: Request) -> Response:
        return JSONResponse({"status": "ok"})

    return server
