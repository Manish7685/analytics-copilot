"""Public API of the copilot: login, ask, follow the run, approve."""

import json
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from copilot_gateway.runs import RunError, RunService
from copilot_gateway.security import AuthConfig, RateLimit

Backend = AbstractAsyncContextManager[RunService]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Body):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class Question(Body):
    question: str = Field(min_length=1, max_length=1000)
    strategy: Literal["s1", "s2", "s3", "s4", "s5"] = "s4"


class Decision(Body):
    approved: bool


def create_app(
    auth: AuthConfig | None = None,
    backend: Backend | None = None,
    *,
    logins_per_minute: int = 5,
    runs_per_minute: int = 10,
) -> FastAPI:
    """Without ``auth`` and ``backend`` only the health route works; the rest answer 503."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if backend is None:
            yield
            return
        async with backend as service:
            app.state.service = service
            yield

    app = FastAPI(title="Analytics Copilot", version="0.1.0", lifespan=lifespan)
    app.state.service = None
    login_limit, run_limit = RateLimit(logins_per_minute), RateLimit(runs_per_minute)
    bearer = HTTPBearer(auto_error=False)

    def configured() -> AuthConfig:
        if auth is None:
            raise HTTPException(503, "the gateway is not configured")
        return auth

    def current_user(
        config: Annotated[AuthConfig, Depends(configured)],
        given: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> str:
        user = config.user(given.credentials) if given else None
        if user is None:
            raise HTTPException(401, "log in first", {"WWW-Authenticate": "Bearer"})
        return user

    def runs(request: Request) -> RunService:
        service: RunService | None = request.app.state.service
        if service is None:
            raise HTTPException(503, "the gateway is not configured")
        return service

    User = Annotated[str, Depends(current_user)]
    Service = Annotated[RunService, Depends(runs)]

    @app.exception_handler(RunError)
    async def run_error(_: Request, error: RunError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=error.status)

    @app.get("/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/v1/auth/token")
    def token(
        body: Login, request: Request, config: Annotated[AuthConfig, Depends(configured)]
    ) -> dict[str, Any]:
        if not login_limit.allow(request.client.host if request.client else "?"):
            raise HTTPException(429, "too many login attempts; wait a minute")
        issued = config.login(body.username, body.password)
        if issued is None:
            raise HTTPException(401, "wrong username or password")
        return {"access_token": issued, "token_type": "bearer", "expires_in": config.ttl_s}

    @app.post("/v1/runs", status_code=202)
    async def ask(body: Question, user: User, service: Service) -> dict[str, str]:
        if not run_limit.allow(user):
            raise HTTPException(429, "too many questions; wait a minute")
        return {"run_id": service.start(user, body.question, body.strategy)}

    @app.get("/v1/runs/{run_id}")
    async def show(run_id: str, user: User, service: Service) -> dict[str, Any]:
        return await service.view(user, run_id)

    @app.get("/v1/runs/{run_id}/events")
    async def follow(
        run_id: str, user: User, service: Service, after: int = -1
    ) -> StreamingResponse:
        await service.view(user, run_id)  # a 404 before the stream starts, not inside it

        async def stream() -> AsyncIterator[str]:
            async for event in service.events(user, run_id, after):
                if event is None:
                    yield ": waiting\n\n"
                else:
                    yield f"id: {event['seq']}\ndata: {json.dumps(event, default=str)}\n\n"

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"}
        )

    @app.post("/v1/runs/{run_id}/approval", status_code=202)
    async def decide(run_id: str, body: Decision, user: User, service: Service) -> dict[str, str]:
        await service.approve(user, run_id, body.approved)
        return {"run_id": run_id}

    return app
