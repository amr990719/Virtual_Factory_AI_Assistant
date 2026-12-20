"""Real PostgreSQL and Neo4j for the integration tests, and a way to break the connection to them.

Start them with `docker compose -f ../deployment/compose.test.yaml up -d --wait`.
"""

import asyncio
import contextlib
import functools
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from neo4j import AsyncDriver, AsyncGraphDatabase
from sqlalchemy import URL, make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine

from factory.contract.build import SnapshotBuilder
from factory.domain.config import FactoryConfig
from factory.persistence.engine import create_engine
from factory.persistence.store import PostgresRunStore
from factory.runtime.session import SimulationSession, StepRecord

POSTGRES = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://test:test-only@127.0.0.1:55432/test"
)
NEO4J = os.environ.get("TEST_NEO4J_URI", "bolt://127.0.0.1:57687")
NEO4J_AUTH = ("neo4j", os.environ.get("TEST_NEO4J_PASSWORD", "test-only-password"))


def in_loop[**P](test: Callable[P, Awaitable[None]]) -> Callable[P, None]:
    """Runs an async test in its own event loop, and fails it if it takes far too long."""

    @functools.wraps(test)
    def run(*args: P.args, **kwargs: P.kwargs) -> None:
        async def limited() -> None:
            async with asyncio.timeout(90):
                await test(*args, **kwargs)

        asyncio.run(limited())

    return run


async def until(condition: Callable[[], Any], timeout: float = 20.0) -> None:
    async with asyncio.timeout(timeout):
        while True:
            result = condition()
            if asyncio.iscoroutine(result):
                result = await result
            if result:
                return
            await asyncio.sleep(0.01)


async def execute(url: str, *statements: str) -> None:
    """Outside a transaction, as CREATE DATABASE needs it."""
    engine = create_engine(url)
    try:
        async with engine.connect() as connection:
            connection = await connection.execution_options(isolation_level="AUTOCOMMIT")
            for statement in statements:
                await connection.execute(text(statement))
    finally:
        await engine.dispose()


def database_url(name: str) -> str:
    return make_url(POSTGRES).set(database=name).render_as_string(hide_password=False)


@asynccontextmanager
async def engine_for(url: str | URL) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(url)
    try:
        yield engine
    finally:
        await engine.dispose()


@asynccontextmanager
async def graph_driver(uri: str = NEO4J) -> AsyncIterator[AsyncDriver]:
    driver = AsyncGraphDatabase.driver(
        uri,
        auth=NEO4J_AUTH,
        connection_timeout=3,
        connection_acquisition_timeout=3,
        max_transaction_retry_time=0.5,
    )
    try:
        yield driver
    finally:
        await driver.close()


async def rows(engine: AsyncEngine, query: str, **parameters: Any) -> list[tuple[Any, ...]]:
    async with engine.connect() as connection:
        return [tuple(row) for row in (await connection.execute(text(query), parameters)).all()]


async def scalar(engine: AsyncEngine, query: str, **parameters: Any) -> Any:
    return (await rows(engine, query, **parameters))[0][0]


@dataclass
class Played:
    session: SimulationSession
    records: list[StepRecord]
    store: PostgresRunStore

    @property
    def run_id(self) -> str:
        return self.session.run.run_id


async def play(
    config: FactoryConfig, engine: AsyncEngine, scenario: str, steps: int, seed: int | None = None
) -> Played:
    """Runs and stores a scenario as fast as possible, without the owner. The run stays active."""
    store = PostgresRunStore(engine, SnapshotBuilder(config))
    session = SimulationSession(config, scenario, seed=seed)
    await store.start_run(session.run, None)
    records = []
    for _ in range(steps):
        record = session.step()
        await store.commit_step(session.run, record, session.floor())
        records.append(record)
    return Played(session, records, store)


class Proxy:
    """A TCP proxy in front of a database, to cut the connection at a chosen moment."""

    def __init__(self, host: str, port: int) -> None:
        self._target = (host, port)
        self._server: asyncio.Server | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._writers: set[asyncio.StreamWriter] = set()
        self.is_cut = False
        self.cut_before: bytes | None = None  # once: cut instead of forwarding this
        self.lose_reply_to: bytes | None = None  # once: forward this, then cut before the reply
        self.triggered = 0

    @property
    def port(self) -> int:
        assert self._server is not None
        return int(self._server.sockets[0].getsockname()[1])

    async def __aenter__(self) -> "Proxy":
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        return self

    async def __aexit__(self, *_: object) -> None:
        assert self._server is not None
        self._server.close()
        self.cut()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    def cut(self) -> None:
        self.is_cut = True
        for writer in list(self._writers):
            writer.transport.abort()

    def restore(self) -> None:
        self.is_cut = False

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self.is_cut:
            writer.transport.abort()
            return
        there_reader, there_writer = await asyncio.open_connection(*self._target)
        pair = {writer, there_writer}
        self._writers |= pair
        muted = asyncio.Event()

        async def up() -> None:
            while data := await reader.read(65536):
                if self.cut_before is not None and self.cut_before in data:
                    self.cut_before = None
                    self.triggered += 1
                    break
                lose = self.lose_reply_to is not None and self.lose_reply_to in data
                if lose:
                    self.lose_reply_to = None
                    self.triggered += 1
                    muted.set()
                there_writer.write(data)
                await there_writer.drain()
                if lose:
                    await asyncio.sleep(0.3)  # the server has certainly done it by now
                    break

        async def down() -> None:
            while data := await there_reader.read(65536):
                if not muted.is_set():
                    writer.write(data)
                    await writer.drain()

        tasks = [asyncio.create_task(up()), asyncio.create_task(down())]
        self._tasks |= set(tasks)
        with contextlib.suppress(OSError):
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks -= set(tasks)
        for one in pair:
            one.transport.abort()
        self._writers -= pair
