import os

import httpx
import uvicorn
from copilot_common.auth import BearerAuth
from mcp.server.transport_security import TransportSecuritySettings

from copilot_mcp_docs.server import RagApi, create_server

PORT = int(os.environ.get("PORT", "8102"))
# Host names clients may use (DNS-rebinding protection): the Compose service name and loopback.
HOSTS = os.environ.get("MCP_ALLOWED_HOSTS", f"127.0.0.1:{PORT},localhost:{PORT}").split(",")
UPSTREAM = os.environ.get("RAG_API_URL", "http://127.0.0.1:8000")

client = httpx.AsyncClient(
    base_url=UPSTREAM, timeout=float(os.environ.get("UPSTREAM_TIMEOUT", "180"))
)
app = create_server(RagApi(client)).streamable_http_app(
    transport_security=TransportSecuritySettings(allowed_hosts=HOSTS)
)
uvicorn.run(
    BearerAuth(app, os.environ.get("COP_INTERNAL_TOKEN", ""), frozenset({"/health"})),
    host=os.environ.get("HOST", "127.0.0.1"),
    port=PORT,
)
