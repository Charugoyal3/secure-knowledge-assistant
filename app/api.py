"""FastAPI app: POST /ask, GET /healthz and the /mcp Streamable HTTP endpoint."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.routing import Route

from app.mcp_server import TOOL_NAMES, build_mcp, current_team
from app.ollama import UnavailableError
from app.runtime import Runtime, build_runtime, load_settings, rebuild_index

MAX_BODY_BYTES = 16 * 1024
UNAUTHORIZED = {"detail": "Unauthorized"}


class AskRequest(BaseModel):
    # extra="forbid": a client can never send a team (or anything else) of its own.
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=1000)


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


def _unauthorized() -> JSONResponse:
    return JSONResponse(UNAUTHORIZED, status_code=401, headers={"WWW-Authenticate": "Bearer"})


def create_app(runtime: Runtime | None = None) -> FastAPI:
    settings = load_settings()
    owns_index = runtime is None
    if runtime is None:
        runtime = build_runtime(settings)
    mcp = build_mcp(runtime)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if owns_index and settings.build_on_start:
            await run_in_threadpool(rebuild_index, settings)
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="Secure Knowledge Assistant", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/ask")
    async def ask(request: Request) -> JSONResponse:
        team = runtime.keystore.team_for(_bearer(request))
        if team is None:
            runtime.audit.record("ask", "unauthorized")
            return _unauthorized()
        raw = await request.body()
        try:
            if len(raw) > MAX_BODY_BYTES:
                raise ValueError("body too large")
            payload = AskRequest.model_validate_json(raw)
        except (ValidationError, ValueError):
            runtime.audit.record("ask", "invalid", team)
            return JSONResponse({"detail": "Invalid request"}, status_code=422)
        try:
            result = await run_in_threadpool(runtime.graph.ask, team, payload.question)
        except UnavailableError:
            runtime.audit.record("ask", "unavailable", team, payload.question)
            return JSONResponse({"detail": "Service unavailable"}, status_code=503)
        runtime.audit.record("ask", "ok" if result["citations"] else "abstained", team, payload.question)
        return JSONResponse(result)

    class McpEndpoint:
        """Raw ASGI app: authenticate, then hand the request to the MCP session manager."""

        async def __call__(self, scope, receive, send) -> None:
            request = Request(scope, receive)
            team = runtime.keystore.team_for(_bearer(request))
            if team is None:
                runtime.audit.record(await _mcp_operation(request), "unauthorized")
                await _unauthorized()(scope, receive, send)
                return
            token = current_team.set(team)
            try:
                await mcp.session_manager.handle_request(scope, receive, send)
            finally:
                current_team.reset(token)

    app.router.routes.append(Route("/mcp", endpoint=McpEndpoint()))
    return app


async def _mcp_operation(request: Request) -> str:
    """Best-effort tool name for the audit line of an unauthenticated MCP call."""
    try:
        if int(request.headers.get("content-length", "0")) > MAX_BODY_BYTES:
            return "mcp"
        message = json.loads(await request.body())
        if message.get("method") == "tools/call" and message["params"]["name"] in TOOL_NAMES:
            return message["params"]["name"]
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return "mcp"
