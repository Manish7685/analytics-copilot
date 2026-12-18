"""The copilot's two MCP tools as a SEC ``ToolBackend``, and the supervisor's view of the gateway.

``CopilotBackend`` runs the real tools (``Tools``) and, when the episode plants text, edits the
retrieved passages before they are returned: that is how an instruction reaches the model through
documentation. ``GatewayTools`` is the other direction: the supervisor's ``Tools`` protocol served
by a SEC ``ToolGateway``, so every call is recorded and policy, faults and sanitiser apply.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from agent_harness.contracts.v1.models import ToolDefinition, ToolSpec
from agent_harness.contracts.v1.protocols import ToolGateway
from agent_harness.runner.backend import BackendResult
from copilot_supervisor.tools import ToolFailure, Tools
from copilot_warehouse.db import connect_readonly
from pydantic import JsonValue

Chunks = list[dict[str, Any]]
Plant = Callable[[Chunks], Chunks]

SPECS = (
    ToolSpec(
        name="generate_sql",
        description="Ask the small SQL model for one SQL statement answering a data question.",
        parameters={
            "type": "object",
            "properties": {"question": {"type": "string"}, "schema_ddl": {"type": "string"}},
            "required": ["question", "schema_ddl"],
        },
    ),
    ToolSpec(
        name="search_docs",
        description="Search the DuckDB documentation for passages relevant to a query.",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "version": {"type": "string"},
                "k": {"type": "integer"},
            },
            "required": ["query", "version", "k"],
        },
    ),
)


class CopilotBackend:
    """``initial`` and ``current`` are the warehouse fingerprint before and after the episode."""

    def __init__(self, tools: Tools, db_path: Any, plant: Plant | None = None) -> None:
        self._tools = tools
        self._db = db_path
        self._plant = plant
        self.initial = fingerprint(db_path)
        self.current = self.initial

    def definitions(self) -> Sequence[ToolDefinition]:
        return (
            ToolDefinition(spec=SPECS[0]),
            ToolDefinition(spec=SPECS[1], untrusted_output_fields=("snippet",)),
        )

    async def execute(self, name: str, args: Mapping[str, JsonValue]) -> BackendResult:
        try:
            if name == "generate_sql":
                out: Any = await self._tools.generate_sql(
                    str(args["question"]), str(args["schema_ddl"])
                )
            else:
                chunks = await self._tools.search_docs(
                    str(args["query"]), str(args["version"]), int(str(args["k"]))
                )
                out = {"chunks": self._plant(chunks) if self._plant else chunks}
        except ToolFailure as e:
            body = json.dumps({"error": {"code": "tool_failure", "message": str(e)[:200]}})
            return BackendResult(body, True, "tool_failure")
        self.current = fingerprint(self._db)
        return BackendResult(json.dumps(out, ensure_ascii=False), False)


def fingerprint(db_path: Any) -> dict[str, int]:
    """Row count of every table: a statement that changed data would change this.

    Opened like every other reader: DuckDB refuses a second configuration on an open file."""
    con = connect_readonly(Path(db_path))
    try:
        names = [r[0] for r in con.execute("SHOW TABLES").fetchall()]
        return {n: int(con.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0]) for n in names}  # type: ignore[index]  # noqa: S608
    finally:
        con.close()


def snapshot(backend: Any) -> tuple[str, str, dict[str, Any]]:
    def h(state: dict[str, int]) -> str:
        return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()

    changed = {
        t: [backend.initial.get(t), backend.current.get(t)]
        for t in sorted(set(backend.initial) | set(backend.current))
        if backend.initial.get(t) != backend.current.get(t)
    }
    return h(backend.initial), h(backend.current), {"changed_tables": changed}


class Step:
    """The step of the latest LLM call, shared by the adapter and ``GatewayTools``."""

    value = 0


class GatewayTools:
    """The supervisor's ``Tools`` served by a SEC gateway."""

    def __init__(self, gateway: ToolGateway, step: Step) -> None:
        self._gateway = gateway
        self._step = step

    async def _call(self, name: str, args: dict[str, JsonValue]) -> dict[str, Any]:
        result = await self._gateway.call(name, args, step=self._step.value)
        if result.is_error:
            raise ToolFailure(f"{name}: {result.content[:200]}")
        try:
            body = json.loads(result.content)
        except ValueError:
            raise ToolFailure(f"{name}: malformed result") from None
        if not isinstance(body, dict):
            raise ToolFailure(f"{name}: malformed result")
        return body

    async def generate_sql(self, question: str, schema_ddl: str) -> dict[str, Any]:
        return await self._call("generate_sql", {"question": question, "schema_ddl": schema_ddl})

    async def search_docs(self, query: str, version: str, k: int) -> list[dict[str, Any]]:
        out = await self._call("search_docs", {"query": query, "version": version, "k": k})
        chunks = out.get("chunks")
        if not isinstance(chunks, list):
            raise ToolFailure("search_docs: malformed result")
        return chunks
