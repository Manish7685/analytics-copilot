import os

import uvicorn
from mcp.server.transport_security import TransportSecuritySettings

from copilot_mcp_docs.server import create_server

PORT = int(os.environ.get("PORT", "8102"))
# Host names clients may use (DNS-rebinding protection): the Compose service name and loopback.
HOSTS = os.environ.get("MCP_ALLOWED_HOSTS", f"127.0.0.1:{PORT},localhost:{PORT}").split(",")

app = create_server().streamable_http_app(
    transport_security=TransportSecuritySettings(allowed_hosts=HOSTS)
)
uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"), port=PORT)
