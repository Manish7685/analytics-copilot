import os

import httpx
import uvicorn
from copilot_common.auth import BearerAuth
from mcp.server.transport_security import TransportSecuritySettings

from copilot_mcp_sql.server import SqlApi, create_server

PORT = int(os.environ.get("PORT", "8101"))
# Host names clients may use (DNS-rebinding protection): the Compose service name and loopback.
HOSTS = os.environ.get("MCP_ALLOWED_HOSTS", f"127.0.0.1:{PORT},localhost:{PORT}").split(",")
UPSTREAM = os.environ.get("SQL_API_URL", "http://127.0.0.1:8000")

client = httpx.AsyncClient(
    base_url=UPSTREAM, timeout=float(os.environ.get("UPSTREAM_TIMEOUT", "180"))
)
app = create_server(SqlApi(client, os.environ.get("SQL_MODEL") or None)).streamable_http_app(
    transport_security=TransportSecuritySettings(allowed_hosts=HOSTS)
)
uvicorn.run(
    BearerAuth(app, os.environ.get("COP_INTERNAL_TOKEN", ""), frozenset({"/health"})),
    host=os.environ.get("HOST", "127.0.0.1"),
    port=PORT,
)
