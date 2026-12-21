"""Serves the real application on a free port, on real databases."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import uvicorn
from sqlalchemy import make_url
from websockets.asyncio.client import ClientConnection, connect

from factory.ai.settings import AiSettings
from factory.api.app import create_app, uvicorn_options
from factory.api.backend import Backend
from factory.api.settings import Settings
from factory.contract.models import StateMessage, StatusMessage

from .databases import NEO4J, NEO4J_AUTH, until

TOKEN = "a-test-token-of-some-length"


class Api:
    def __init__(self, server: uvicorn.Server, backend: Backend, port: int) -> None:
        self.server = server
        self.backend = backend
        self.port = port
        self.public = httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=20)
        self.admin = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", timeout=20, headers={"X-Admin-Token": TOKEN}
        )

    async def get(self, path: str, **params: Any) -> Any:
        response = await self.public.get(path, params=params)
        assert response.status_code == 200, response.text
        return response.json()

    async def post(self, path: str, body: dict[str, Any] | None = None, code: int = 202) -> Any:
        response = await self.admin.post(path, json=body)
        assert response.status_code == code, response.text
        return response.json()

    async def pace(self, pace: float) -> None:
        response = await self.admin.put("/api/simulation/pace", json={"pace": pace})
        assert response.status_code == 200, response.text

    async def sequence(self) -> int:
        return int((await self.get("/api/snapshot"))["snapshot"]["sequence"])

    def live(self, **options: Any) -> connect:
        return connect(f"ws://127.0.0.1:{self.port}/api/live", **options)


def make_settings(database: str, **changes: Any) -> Settings:
    url = make_url(database)
    values: dict[str, Any] = {
        "postgres_host": url.host,
        "postgres_port": url.port,
        "postgres_db": url.database,
        "postgres_user": url.username,
        "postgres_password": url.password,
        "neo4j_uri": NEO4J,
        "neo4j_password": NEO4J_AUTH[1],
        "admin_token": TOKEN,
    }
    return Settings(**(values | changes))


@asynccontextmanager
async def serving(
    settings: Settings, wait: bool = True, ai_settings: AiSettings | None = None
) -> AsyncIterator[Api]:
    app = create_app(settings, ai_settings or AiSettings(mode="demo"))
    options = uvicorn_options(settings) | {"port": 0, "timeout_graceful_shutdown": 1}
    server = uvicorn.Server(uvicorn.Config(app, **options))
    task = asyncio.create_task(server.serve())
    await until(lambda: server.started or task.done())
    port = server.servers[0].sockets[0].getsockname()[1]
    api = Api(server, app.state.backend, port)
    try:
        if wait:
            await until(lambda: api.backend.hub.snapshot() is not None)
        yield api
    finally:
        await api.public.aclose()
        await api.admin.aclose()
        server.should_exit = True
        await task


async def receive(socket: ClientConnection) -> dict[str, Any]:
    async with asyncio.timeout(10):
        message: dict[str, Any] = json.loads(await socket.recv())
    return message


async def next_state(socket: ClientConnection) -> dict[str, Any]:
    while True:
        message = await receive(socket)
        if message["type"] != "status":
            StateMessage.model_validate(message)
            return message
        StatusMessage.model_validate(message)
