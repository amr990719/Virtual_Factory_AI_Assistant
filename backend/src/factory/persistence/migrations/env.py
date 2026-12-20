"""Alembic environment. The connection comes from factory.persistence.migrate."""

from alembic import context

from factory.persistence.tables import metadata

connection = context.config.attributes.get("connection")
if connection is None:
    raise RuntimeError("run migrations through factory.persistence.migrate")
context.configure(connection=connection, target_metadata=metadata)
context.run_migrations()
