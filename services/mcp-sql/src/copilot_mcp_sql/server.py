"""MCP server A: SQL generation by the released text-to-SQL model (contract I1).

It only generates. Running SQL is deliberately not a tool: the supervisor does that itself, after
validation and the approval gate.
"""

from __future__ import annotations

from typing import Annotated, Literal

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


class GeneratedSql(BaseModel):
    status: Literal["ok", "no_sql"]
    sql: str | None
    model: str
    gguf_sha256: str | None
    prompt_tokens: int | None
    output_tokens: int | None
    latency_ms: float | None  # generation only; model load time is reported apart
    load_ms: float | None


class SqlApi:
    """The released API's ``/v1``."""

    def __init__(self, client: httpx.AsyncClient, model: str | None = None) -> None:
        self.client = client
        self.model = model
        self._hashes: dict[str, str | None] = {}

    async def _hash(self, model: str) -> str | None:
        if model not in self._hashes:
            response = await self.client.get("/v1/models")
            response.raise_for_status()
            self._hashes = {m["name"]: m.get("sha256") for m in response.json()["models"]}
        return self._hashes.get(model)

    async def generate(self, question: str, schema_ddl: str) -> GeneratedSql:
        body = {"question": question, "schema_ddl": schema_ddl}
        if self.model:
            body["model"] = self.model
        try:
            response = await self.client.post("/v1/generate", json=body)
            if response.status_code != 200:
                error = response.json().get("error", {})
                raise ToolError(f"sql_api {response.status_code}: {error.get('code', 'error')}")
            data = response.json()
            timing = data["timing"]
            return GeneratedSql(
                status=data["status"],
                sql=data["sql"],
                model=data["model"],
                gguf_sha256=await self._hash(data["model"]),
                prompt_tokens=timing.get("prompt_tokens"),
                output_tokens=timing.get("gen_tokens"),
                latency_ms=timing.get("latency_ms"),
                load_ms=timing.get("load_ms"),
            )
        except httpx.TimeoutException:
            raise ToolError("sql_api timeout") from None
        except (httpx.HTTPError, ValueError, KeyError):
            raise ToolError("sql_api unavailable or gave an unreadable answer") from None


def create_server(api: SqlApi) -> MCPServer:
    server = MCPServer("copilot-sql")

    @server.tool()
    async def generate_sql(
        question: Annotated[str, Field(min_length=1, max_length=1_000)],
        schema_ddl: Annotated[str, Field(min_length=1, max_length=20_000)],
    ) -> GeneratedSql:
        """Write one SQL query (SQLite dialect) for a question about the given schema."""
        return await api.generate(question, schema_ddl)

    @server.custom_route("/health", methods=["GET"])  # type: ignore[untyped-decorator]
    async def health(_: Request) -> Response:
        return JSONResponse({"status": "ok"})

    return server
