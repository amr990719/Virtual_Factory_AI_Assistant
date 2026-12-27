"""The outbox from the projector's side."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from . import tables as t
from .engine import transaction
from .graph_data import GraphData, GraphRun, graph_data, graph_runs
from .outbox import Payload

# Any fixed number: only one projector or rebuild may work at a time, whatever the process.
PROJECTION_LOCK = 7_205_002
TRY_EVERY_S = 0.1


class ProjectionBusy(Exception):
    """Another process has been working on the graph for a while, probably rebuilding it."""


@dataclass(frozen=True, slots=True)
class OutboxEntry:
    outbox_id: int
    run_id: str
    sequence: int
    payload: Payload


@dataclass(frozen=True, slots=True)
class Backlog:
    """How far the graph is behind the active run."""

    run_id: str | None
    committed_sequence: int
    pending: int
    first_pending_sequence: int | None  # of the active run
    oldest_pending_at: datetime | None
    last_projected: int  # the highest outbox number in the graph, or 0
    checked_at: datetime


class Outbox:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @asynccontextmanager
    async def exclusively(self, patience_s: float | None = None) -> AsyncIterator["LockedOutbox"]:
        """Waits for its turn. With `patience_s`, raises ProjectionBusy after that time."""
        key = {"key": PROJECTION_LOCK}
        async with transaction(self._engine) as db:
            if patience_s is None:
                await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), key)
            else:
                while not await db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), key):
                    if patience_s <= 0:
                        raise ProjectionBusy
                    patience_s -= TRY_EVERY_S
                    await asyncio.sleep(TRY_EVERY_S)
            yield LockedOutbox(db)

    async def backlog(self) -> Backlog:
        o = t.graph_outbox.c
        active = select(t.runs.c.run_id, t.runs.c.last_sequence).where(t.runs.c.status == "RUNNING")
        async with transaction(self._engine) as db:
            run = (await db.execute(active)).one_or_none()
            run_id = run.run_id if run else None
            row = (
                await db.execute(
                    select(
                        func.count().label("pending"),
                        func.min(o.created_at).label("oldest"),
                        func.min(o.sequence).filter(o.run_id == run_id).label("first"),
                        func.now().label("checked_at"),
                    ).where(o.projected_at.is_(None))
                )
            ).one()
            last_projected = await LockedOutbox(db).last_projected()
        return Backlog(
            run_id=run_id,
            committed_sequence=run.last_sequence if run else 0,
            pending=row.pending,
            first_pending_sequence=row.first,
            oldest_pending_at=row.oldest,
            last_projected=last_projected,
            checked_at=row.checked_at,
        )


class LockedOutbox:
    def __init__(self, db: AsyncConnection) -> None:
        self._db = db

    async def store_id(self) -> str:
        return str(await self._db.scalar(select(t.store_identity.c.store_id)))

    async def last_projected(self) -> int:
        o = t.graph_outbox.c
        query = select(func.max(o.outbox_id)).where(o.projected_at.is_not(None))
        return await self._db.scalar(query) or 0

    async def pending(self, limit: int) -> Sequence[OutboxEntry]:
        o = t.graph_outbox.c
        query = select(o.outbox_id, o.run_id, o.sequence, o.payload)
        query = query.where(o.projected_at.is_(None)).order_by(o.outbox_id).limit(limit)
        rows = (await self._db.execute(query)).all()
        return [OutboxEntry(r.outbox_id, r.run_id, r.sequence, r.payload) for r in rows]

    async def runs_for_graph(self) -> list[GraphRun]:
        return await graph_runs(self._db)

    async def data_for_graph(self, run: GraphRun, after: int, through: int) -> GraphData:
        return await graph_data(self._db, run, after, through)

    async def first_pending_after(self, run_id: str, outbox_id: int) -> int | None:
        """The first durable change still outside the selected prefix for this run."""
        o = t.graph_outbox.c
        result = await self._db.scalar(
            select(func.min(o.sequence)).where(
                o.run_id == run_id, o.outbox_id > outbox_id, o.projected_at.is_(None)
            )
        )
        return int(result) if result is not None else None

    async def pending_through_step(self, run_id: str, sequence: int) -> Sequence[OutboxEntry]:
        """Complete the step at a batch boundary, preserving the global outbox prefix."""
        o = t.graph_outbox.c
        other = (
            select(func.min(o.outbox_id))
            .where(o.projected_at.is_(None), o.run_id != run_id)
            .scalar_subquery()
        )
        query = (
            select(o.outbox_id, o.run_id, o.sequence, o.payload)
            .where(
                o.projected_at.is_(None),
                o.run_id == run_id,
                o.sequence <= sequence,
                (o.outbox_id < other) | other.is_(None),
            )
            .order_by(o.outbox_id)
        )
        return [
            OutboxEntry(r.outbox_id, r.run_id, r.sequence, r.payload)
            for r in (await self._db.execute(query)).all()
        ]

    async def mark_projected(self, entries: Sequence[OutboxEntry]) -> None:
        o = t.graph_outbox.c
        ids = [e.outbox_id for e in entries]
        await self._db.execute(
            update(t.graph_outbox).where(o.outbox_id.in_(ids)).values(projected_at=func.now())
        )

    async def replay_everything(self) -> int:
        """Every entry counts as pending again. Returns how many there are."""
        result = await self._db.execute(update(t.graph_outbox).values(projected_at=None))
        return result.rowcount
