from __future__ import annotations

import pytest
from copilot_gateway.app import create_app
from copilot_mcp_docs.server import create_server as docs_server
from copilot_mcp_sql.server import create_server as sql_server
from fastapi.testclient import TestClient
from mcp.server import MCPServer


@pytest.mark.smoke
def test_gateway_health() -> None:
    assert TestClient(create_app()).get("/v1/health").json() == {"status": "ok"}


@pytest.mark.smoke
@pytest.mark.parametrize("server", [sql_server(), docs_server()])
def test_mcp_health(server: MCPServer) -> None:
    with TestClient(server.streamable_http_app()) as client:
        assert client.get("/health").json() == {"status": "ok"}
