import asyncio
import uuid
from collections.abc import Iterator

import pytest

from factory.domain.config import FactoryConfig, load_config
from factory.persistence.migrate import migrate
from support.databases import (
    POSTGRES,
    database_url,
    engine_for,
    execute,
    graph_driver,
)


@pytest.fixture(scope="session")
def config() -> FactoryConfig:
    return load_config()


@pytest.fixture(scope="session")
def migrated_template() -> Iterator[str]:
    """A migrated database to copy. Without PostgreSQL the tests fail: they are never skipped."""
    name = f"template_{uuid.uuid4().hex}"

    async def create() -> None:
        await execute(POSTGRES, f"CREATE DATABASE {name}")
        async with engine_for(database_url(name)) as engine:
            await migrate(engine)

    asyncio.run(create())
    yield name
    asyncio.run(execute(POSTGRES, f"DROP DATABASE {name} WITH (FORCE)"))


@pytest.fixture
def database(migrated_template: str) -> Iterator[str]:
    """The URL of this test's own, empty database."""
    name = f"test_{uuid.uuid4().hex}"
    asyncio.run(execute(POSTGRES, f"CREATE DATABASE {name} TEMPLATE {migrated_template}"))
    url = database_url(name)
    asyncio.run(execute(url, "UPDATE store_identity SET store_id = gen_random_uuid()"))
    yield url
    asyncio.run(execute(POSTGRES, f"DROP DATABASE {name} WITH (FORCE)"))


@pytest.fixture
def empty_graph() -> None:
    """There is only one graph, so its tests must be in the xdist group `neo4j`."""

    async def empty() -> None:
        async with graph_driver() as driver:
            await driver.execute_query("MATCH (n) DETACH DELETE n", database_="neo4j")

    asyncio.run(empty())
