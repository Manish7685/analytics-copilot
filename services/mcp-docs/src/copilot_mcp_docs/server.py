"""The copilot-docs MCP server. COP-1: health route only."""

from __future__ import annotations

from mcp.server import MCPServer
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


def create_server() -> MCPServer:
    server = MCPServer("copilot-docs")

    @server.custom_route("/health", methods=["GET"])  # type: ignore[untyped-decorator]
    async def health(_: Request) -> Response:
        return JSONResponse({"status": "ok"})

    return server
