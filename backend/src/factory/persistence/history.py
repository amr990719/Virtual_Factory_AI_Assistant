"""Bounded reads of what was committed."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Row, Select, case, func, select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from factory.contract import models as m
from factory.domain.events import CLOSED_STATUSES

from . import tables as t
from .engine import transaction

MAX_POINTS = 2000
MAX_EVENTS = 500


class UnknownRun(Exception):
    pass


class History:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def ping(self) -> None:
        async with transaction(self._engine) as db:
            await db.execute(select(1))

    async def runs(self, limit: int = 50) -> list[m.RunSummary]:
        query = select(t.runs).order_by(t.runs.c.started_at.desc()).limit(limit)
        async with transaction(self._engine) as db:
            return [_run_summary(row) for row in (await db.execute(query)).all()]

    async def run(self, run_id: str) -> m.RunSummary:
        query = select(t.runs).where(t.runs.c.run_id == run_id)
        async with transaction(self._engine) as db:
            row = (await db.execute(query)).one_or_none()
        if row is None:
            raise UnknownRun(run_id)
        return _run_summary(row)

    async def readings(
        self,
        run_id: str,
        sensor_id: str,
        unit: str,
        from_s: float | None = None,
        to_s: float | None = None,
        max_points: int = 500,
    ) -> m.ReadingHistory:
        """Samples in (from_s, to_s], averaged over equal buckets if there are too many."""
        r = t.readings.c
        wanted = [r.run_id == run_id, r.sensor_id == sensor_id]
        if from_s is not None:
            wanted.append(r.simulated_time > from_s)
        if to_s is not None:
            wanted.append(r.simulated_time <= to_s)
        size, rows = 1, []
        async with transaction(self._engine) as db:
            as_of = await _last_sequence(db, run_id)
            limits = select(func.min(r.sequence), func.max(r.sequence)).where(*wanted)
            first, last = (await db.execute(limits)).one()
            if first is not None:
                size = max(1, -(-(last - first + 1) // max_points))
                bucket = func.div(r.sequence - first, size).label("bucket")
                query = (
                    select(
                        bucket,
                        func.min(r.simulated_time).label("from_s"),
                        func.max(r.simulated_time).label("to_s"),
                        func.count(r.value).label("samples"),
                        func.avg(r.value).label("mean"),
                        func.min(r.value).label("minimum"),
                        func.max(r.value).label("maximum"),
                        func.avg(r.expected).label("expected_mean"),
                    )
                    .where(*wanted)
                    .group_by("bucket")
                    .order_by("bucket")
                )
                rows = list((await db.execute(query)).all())
        return m.ReadingHistory(
            run_id=run_id,
            sensor_id=sensor_id,
            unit=unit,
            bucket_steps=size,
            as_of_sequence=as_of,
            points=[
                m.HistoryPoint(
                    from_s=row.from_s,
                    to_s=row.to_s,
                    samples=row.samples,
                    mean=row.mean,
                    minimum=row.minimum,
                    maximum=row.maximum,
                    expected_mean=row.expected_mean,
                )
                for row in rows
            ],
        )

    async def events(
        self,
        run_id: str,
        asset_id: str | None = None,
        event_types: Sequence[str] = (),
        correlation_id: str | None = None,
        from_s: float | None = None,
        to_s: float | None = None,
        before_sequence: int | None = None,
        limit: int = 100,
    ) -> m.EventHistory:
        """Newest first. A page holds whole steps only, so `before_sequence` loses nothing."""
        e = t.events.c
        wanted = [e.run_id == run_id]
        if asset_id is not None:
            wanted.append(e.asset_id == asset_id)
        if event_types:
            wanted.append(e.event_type.in_(event_types))
        if correlation_id is not None:
            wanted.append(e.correlation_id == correlation_id)
        if from_s is not None:
            wanted.append(e.simulated_time > from_s)
        if to_s is not None:
            wanted.append(e.simulated_time <= to_s)
        if before_sequence is not None:
            wanted.append(e.sequence < before_sequence)
        query = select(t.events).where(*wanted).order_by(e.sequence.desc(), e.index.desc())
        async with transaction(self._engine) as db:
            as_of = await _last_sequence(db, run_id)
            rows = list((await db.execute(query.limit(limit + 1))).all())
            more = len(rows) > limit
            if more:
                cut = rows[limit].sequence  # the page would end within or right before this step
                rows = [row for row in rows if row.sequence > cut]
                if not rows:  # this one step has more events than the limit: return all of it
                    rows = list((await db.execute(query.where(e.sequence == cut))).all())
                    more = await _any(db, query.where(e.sequence < cut))
        return m.EventHistory(
            run_id=run_id, as_of_sequence=as_of, events=[_event(row) for row in rows], more=more
        )

    async def command(self, command_id: str) -> m.CommandState | None:
        """An operator's or demo command. The twin's command IDs are not unique across runs."""
        c = t.commands.c
        query = select(t.commands).where(c.command_id == command_id, c.origin != "TWIN").limit(1)
        async with transaction(self._engine) as db:
            row = (await db.execute(query)).one_or_none()
        return None if row is None else _command(row)

    async def commands(
        self,
        run_id: str,
        asset_id: str | None = None,
        origins: Sequence[str] = (),
        actions: Sequence[str] = (),
        to_s: float | None = None,
        limit: int = 50,
    ) -> list[m.CommandState]:
        """Decided commands, newest first."""
        c = t.commands.c
        query = select(t.commands).where(c.run_id == run_id)
        if asset_id is not None:
            query = query.where(c.asset_id == asset_id)
        if origins:
            query = query.where(c.origin.in_(origins))
        if actions:
            query = query.where(c.action.in_(actions))
        if to_s is not None:
            query = query.where(c.simulated_time <= to_s)
        query = query.order_by(c.sequence.desc(), c.command_id.desc()).limit(limit)
        async with transaction(self._engine) as db:
            await _last_sequence(db, run_id)
            rows = (await db.execute(query)).all()
        return [_command(row) for row in rows]

    async def work_orders(
        self, run_id: str, asset_id: str | None = None, limit: int = 100
    ) -> list[m.WorkOrder]:
        """Open ones first, then the newest."""
        w = t.work_orders.c
        query = select(t.work_orders).where(w.run_id == run_id)
        if asset_id is not None:
            query = query.where(w.asset_id == asset_id)
        closed = case((w.status.in_([str(s) for s in CLOSED_STATUSES]), 1), else_=0)
        query = query.order_by(closed, w.created_at.desc(), w.work_order_id.desc()).limit(limit)
        async with transaction(self._engine) as db:
            await _last_sequence(db, run_id)
            rows = (await db.execute(query)).all()
        return [
            m.WorkOrder(
                work_order_id=row.work_order_id,
                episode_id=row.episode_id,
                asset_id=row.asset_id,
                priority=row.priority,
                status=row.status,
                required_skill=row.required_skill,
                reason=row.reason,
                suspected_cause=row.suspected_cause,
                confirmed_causes=row.confirmed_causes,
                repaired_causes=row.repaired_causes,
                engineer_id=row.engineer_id,
                created_at_s=row.created_at,
                updated_at_s=row.updated_at,
            )
            for row in rows
        ]

    async def machine_states(self, run_id: str, at_s: float) -> tuple[float, dict[str, str]] | None:
        """The last stored step up to that time, and each machine's operating state there. None
        when it is no longer kept."""
        a = t.asset_states.c
        latest = (
            select(func.max(a.sequence))
            .where(a.run_id == run_id, a.simulated_time <= at_s)
            .scalar_subquery()
        )
        query = select(a.asset_id, a.operating_state, a.simulated_time).where(
            a.run_id == run_id, a.sequence == latest
        )
        async with transaction(self._engine) as db:
            await _last_sequence(db, run_id)
            rows = (await db.execute(query)).all()
        if not rows:
            return None
        return rows[0].simulated_time, {row.asset_id: row.operating_state for row in rows}

    async def snapshot(self, run_id: str, at_s: float | None = None) -> m.Snapshot | None:
        """The last stored snapshot up to that time. Not every step has one."""
        s = t.snapshots.c
        query = select(s.snapshot).where(s.run_id == run_id)
        if at_s is not None:
            query = query.where(s.simulated_time <= at_s)
        async with transaction(self._engine) as db:
            await _last_sequence(db, run_id)
            data = await db.scalar(query.order_by(s.sequence.desc()).limit(1))
        return None if data is None else m.Snapshot.model_validate(data)


async def _any(db: AsyncConnection, query: Select[Any]) -> bool:
    return (await db.execute(query.limit(1))).first() is not None


async def _last_sequence(db: AsyncConnection, run_id: str) -> int:
    value = await db.scalar(select(t.runs.c.last_sequence).where(t.runs.c.run_id == run_id))
    if value is None:
        raise UnknownRun(run_id)
    return int(value)


def utc_text(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds")


def _run_summary(row: Row[Any]) -> m.RunSummary:
    return m.RunSummary(
        run_id=row.run_id,
        scenario_id=row.scenario_id,
        seed=row.seed,
        config_version=row.config_version,
        status=row.status,
        end_reason=row.end_reason,
        started_at_utc=utc_text(row.started_at),
        ended_at_utc=None if row.ended_at is None else utc_text(row.ended_at),
        last_sequence=row.last_sequence,
        simulated_time_s=row.simulated_time,
        production=row.summary.get("production"),
        downtime_s=row.summary.get("downtime_s", {}),
    )


def _command(row: Row[Any]) -> m.CommandState:
    return m.CommandState(
        command_id=row.command_id,
        run_id=row.run_id,
        origin=row.origin,
        action=row.action,
        asset_id=row.asset_id,
        parameters=row.parameters,
        status=row.status,
        reason=row.reason,
        decided_at_s=row.simulated_time,
        decided_sequence=row.sequence,
    )


def _event(row: Row[Any]) -> m.Event:
    return m.Event(
        event_id=row.event_id,
        run_id=row.run_id,
        sequence=row.sequence,
        index=row._mapping["index"],  # `row.index` is the tuple method
        simulated_time_s=row.simulated_time,
        recorded_at_utc=utc_text(row.recorded_at),
        asset_id=row.asset_id,
        event_type=row.event_type,
        correlation_id=row.correlation_id,
        summary=row.summary,
        payload=row.payload,
    )
