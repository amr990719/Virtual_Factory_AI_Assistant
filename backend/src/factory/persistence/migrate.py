"""Brings the database to the current schema. Runs at every start of the backend.

To add a migration, change tables.py, then run from backend/, with the test databases up:
uv run python -m factory.persistence.migrate "what changed"
"""

import asyncio
import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, text
from sqlalchemy.ext.asyncio import AsyncEngine

from .engine import create_engine, transaction

# Any fixed number: two backends that start together must not both migrate.
MIGRATION_LOCK = 7_205_001


def alembic_config(connection: Connection) -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    config.attributes["connection"] = connection
    return config


async def migrate(engine: AsyncEngine) -> None:
    def upgrade(connection: Connection) -> None:
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": MIGRATION_LOCK})
        command.upgrade(alembic_config(connection), "head")

    async with transaction(engine) as db:
        await db.run_sync(upgrade)


async def _new_revision(url: str, message: str) -> None:
    """Compares tables.py with a migrated database and writes the difference."""

    def revise(connection: Connection) -> None:
        config = alembic_config(connection)
        command.upgrade(config, "head")
        command.revision(config, message, autogenerate=True)

    engine = create_engine(url)
    async with engine.begin() as db:
        await db.run_sync(revise)
    await engine.dispose()


if __name__ == "__main__":
    default = "postgresql+asyncpg://test:test-only@127.0.0.1:55432/test"
    asyncio.run(_new_revision(os.environ.get("TEST_DATABASE_URL", default), sys.argv[1]))
