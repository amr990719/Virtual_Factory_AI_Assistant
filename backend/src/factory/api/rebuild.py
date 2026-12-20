"""`rebuild-graph`: empty the knowledge graph and fill it again from PostgreSQL.

Uses the backend's settings, and works whether or not the backend is running.
"""

import asyncio

from factory.domain.config import load_config
from factory.graph.projector import Projector
from factory.persistence.engine import create_engine
from factory.persistence.projection import Outbox

from .backend import create_driver
from .settings import Settings, load_settings


async def rebuild(settings: Settings) -> int:
    """Returns the number of changes that were projected."""
    engine = create_engine(settings.database_url)
    driver = create_driver(settings)
    try:
        projector = Projector(driver, Outbox(engine), load_config(settings.config_dir))
        queued = await projector.rebuild()
        while await projector.project_batch():
            pass
        return queued
    finally:
        await driver.close()
        await engine.dispose()


def main() -> None:
    print(f"projected {asyncio.run(rebuild(load_settings()))} changes")
