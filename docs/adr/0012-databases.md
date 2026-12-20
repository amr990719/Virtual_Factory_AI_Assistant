# 0012: Database versions and how they are tested

**Status:** accepted, 2026-12-20

**Decision.**

- PostgreSQL 18.7, and Neo4j Community 5.26, the long-term support line. Both are pinned to a patch version, in Compose and in CI.
- SQLAlchemy Core with asyncpg, without the ORM: the code writes rows in bulk and reads aggregates, and has no objects to map.
- Alembic migrations run at every start, under an advisory lock. A test compares them with `tables.py`.
- Neo4j Community has no node keys, so the keys are uniqueness constraints.
- Integration tests use real databases from `compose.test.yaml`, with other ports and without volumes. Each test gets its own PostgreSQL database. Neo4j Community has only one, so its tests run one after the other.
- A TCP proxy in the tests cuts connections at a chosen moment, such as between a commit and its answer.
- If the databases are missing, these tests fail. They are never skipped.

**Consequences.** The Windows job in CI can't run Linux containers, so it leaves the integration tests out. The Linux job runs them all.
