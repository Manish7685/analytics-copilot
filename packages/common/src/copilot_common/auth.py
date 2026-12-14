"""Service-to-service authentication: one bearer token on the internal network."""

from __future__ import annotations

import hmac

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

MIN_TOKEN_CHARS = 16


class BearerAuth:
    """Reject any HTTP request without the token, except the health route."""

    def __init__(self, app: ASGIApp, token: str, open_paths: frozenset[str] = frozenset()) -> None:
        if len(token) < MIN_TOKEN_CHARS:
            raise ValueError(f"the internal token needs at least {MIN_TOKEN_CHARS} characters")
        self.app = app
        self.expected = f"Bearer {token}".encode()
        self.open_paths = open_paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] not in self.open_paths:
            given = dict(scope["headers"]).get(b"authorization", b"")
            if not hmac.compare_digest(given, self.expected):
                response = JSONResponse({"error": "unauthorised"}, status_code=401)
                await response(scope, receive, send)
                return
        elif scope["type"] not in ("http", "lifespan"):
            raise RuntimeError("unsupported connection type")
        await self.app(scope, receive, send)
