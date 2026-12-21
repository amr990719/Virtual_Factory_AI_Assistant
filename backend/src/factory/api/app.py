"""The web application: the live WebSocket, errors, logging, and starting the backend."""

import asyncio
import contextlib
import json
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from neo4j.exceptions import DriverError, Neo4jError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from starlette.websockets import WebSocketDisconnect

from factory.ai.settings import AiSettings
from factory.contract.models import SCHEMA_VERSION
from factory.graph.queries import GraphUnavailable
from factory.persistence.history import UnknownRun
from factory.runtime.owner import OwnerState, OwnerUnavailable, TooManyCommands, WrongRun
from factory.runtime.store import StoreUnavailable

from .backend import Backend
from .hub import TooManyClients
from .logs import request_id, set_up_logging
from .routes import controls, public
from .settings import Settings, load_settings

log = logging.getLogger(__name__)

SEND_TIMEOUT_S = 10.0
RESYNC_PAUSE_S = 0.5  # a snapshot is expensive, and anyone may ask for one
MAX_CLIENT_MESSAGE = 4096
# Windows PowerShell 5.1 reads JSON as Latin-1 unless the encoding is named.
JSON_UTF8 = b"application/json; charset=utf-8"

# --- Live updates ------------------------------------------------------------------------------


def origin_allowed(websocket: WebSocket, allowed: tuple[str, ...]) -> bool:
    """Browsers always send an origin, and CORS doesn't cover WebSockets. Other clients don't."""
    origin = websocket.headers.get("origin")
    if origin is None or origin in allowed:
        return True
    return urlsplit(origin).netloc == websocket.headers.get("host")


async def live(websocket: WebSocket) -> None:
    """A `snapshot` message first, then one `update` per step. Send `resync` for a new snapshot."""
    backend: Backend = websocket.app.state.backend
    if not origin_allowed(websocket, backend.settings.cors_origins):
        await websocket.close(1008)
        return
    await websocket.accept()
    try:
        client = backend.hub.connect()
    except TooManyClients:
        await websocket.close(1013, "too many clients")
        return

    async def send() -> None:
        async for text in backend.hub.messages(client):
            async with asyncio.timeout(SEND_TIMEOUT_S):
                await websocket.send_text(text)

    async def receive() -> None:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return
            if message.get("text") == "resync":
                backend.hub.resync(client)
                await asyncio.sleep(RESYNC_PAUSE_S)  # further requests wait in line

    tasks = [asyncio.create_task(send()), asyncio.create_task(receive())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            error = task.exception()
            if isinstance(error, TimeoutError):
                log.warning("a live client stopped reading and was disconnected")
            elif error is not None and not isinstance(error, (WebSocketDisconnect, RuntimeError)):
                raise error  # RuntimeError: sent after the client had gone
    finally:
        backend.hub.disconnect(client)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


# --- The application ---------------------------------------------------------------------------


class RequestLog:
    """Gives each request an ID, returns it in `X-Request-ID` and logs the outcome."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        given = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        current = given if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", given) else uuid.uuid4().hex
        token = request_id.set(current)
        started, status = time.perf_counter(), 500

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = [
                    (name, JSON_UTF8 if value == b"application/json" else value)
                    for name, value in message["headers"]
                ]
                message["headers"] = [*headers, (b"x-request-id", current.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            routine = scope["path"] == "/api/health" and status == 200
            log.log(
                logging.DEBUG if routine else logging.INFO,
                "request",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": status,
                    "duration_ms": round(1000 * (time.perf_counter() - started), 1),
                },
            )
            request_id.reset(token)


def add_error_handlers(app: FastAPI) -> None:
    def answer(code: int, detail: str) -> JSONResponse:
        return JSONResponse({"detail": detail}, code)

    async def malformed(_: Request, error: Exception) -> Response:
        assert isinstance(error, RequestValidationError)
        # Without the input itself. JSON can't repeat some of it, such as NaN, and ASCII is safe
        # for a message that quotes half a surrogate pair.
        detail = [{key: e[key] for key in ("loc", "msg", "type")} for e in error.errors()]
        return Response(json.dumps({"detail": detail}), 422, media_type="application/json")

    async def no_storage(_: Request, error: Exception) -> JSONResponse:
        log.warning("storage is unavailable: %s", error)
        return answer(503, "storage is unavailable")

    async def no_graph(_: Request, error: Exception) -> JSONResponse:
        log.warning("the graph is unavailable: %s", error)
        return answer(503, "the graph is unavailable")

    async def conflict(request: Request, error: Exception) -> JSONResponse:
        halted = request.app.state.backend.owner.state is OwnerState.HALTED
        return answer(503 if halted else 409, str(error))

    async def too_many(_: Request, error: Exception) -> JSONResponse:
        return answer(429, str(error))

    async def unknown_run(_: Request, error: Exception) -> JSONResponse:
        return answer(404, f"unknown run {error}")

    app.add_exception_handler(RequestValidationError, malformed)
    app.add_exception_handler(StoreUnavailable, no_storage)
    for graph_error in (GraphUnavailable, Neo4jError, DriverError):
        app.add_exception_handler(graph_error, no_graph)
    app.add_exception_handler(OwnerUnavailable, conflict)
    app.add_exception_handler(WrongRun, conflict)
    app.add_exception_handler(TooManyCommands, too_many)
    app.add_exception_handler(UnknownRun, unknown_run)


def create_app(settings: Settings, ai_settings: AiSettings | None = None) -> FastAPI:
    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        backend = Backend(settings, ai_settings)
        app.state.backend = backend
        backend.start()
        try:
            yield
        finally:
            await backend.stop()

    app = FastAPI(
        title="Virtual factory",
        version=SCHEMA_VERSION,
        lifespan=lifespan,
        openapi_url="/api/openapi.json",
    )
    app.include_router(public)
    app.include_router(controls)
    app.add_api_websocket_route("/api/live", live)
    add_error_handlers(app)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST", "PUT"],
            allow_headers=["Content-Type", "X-Admin-Token", "X-Request-ID"],
        )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts))
    app.add_middleware(RequestLog)  # outermost
    return app


def uvicorn_options(settings: Settings) -> dict[str, Any]:
    return {
        "host": settings.host,
        "port": settings.port,
        "workers": 1,  # one process, one simulation
        "log_config": None,
        "access_log": False,
        "ws_max_size": MAX_CLIENT_MESSAGE,
        "server_header": False,
        "timeout_graceful_shutdown": 5,
    }


def main() -> None:
    settings = load_settings()
    set_up_logging()
    uvicorn.run(create_app(settings), **uvicorn_options(settings))
