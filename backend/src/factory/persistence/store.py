"""Writes runs and steps. One step is one transaction, including its outbox row."""

from datetime import datetime
from typing import Any

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from factory.contract.build import (
    SnapshotBuilder,
    build_events,
    build_production,
    expected_value,
)
from factory.domain.commands import CommandRecord
from factory.domain.events import WorkOrderChanged
from factory.domain.observation import FloorSnapshot
from factory.runtime.session import RunInfo, StepRecord
from factory.runtime.store import RunEnd, RunTakenOver

from . import tables as t
from .engine import transaction
from .migrate import migrate
from .outbox import (
    MachineKey,
    Payload,
    machine_keys,
    run_end_payload,
    run_payload,
    step_payload,
)

SNAPSHOT_EVERY_STEPS = 10
START_LOCK = 7_205_003  # any fixed number: backends that start together take turns


class PostgresRunStore:
    def __init__(self, engine: AsyncEngine, builder: SnapshotBuilder) -> None:
        self._engine = engine
        self._builder = builder
        self._projected: dict[str, MachineKey] = {}  # machine states in the outbox so far

    async def prepare(self) -> None:
        await migrate(self._engine)

    async def start_run(self, run: RunInfo, previous: RunEnd | None) -> None:
        async with transaction(self._engine) as db:
            await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": START_LOCK})
            if await db.scalar(select(t.runs.c.run_id).where(t.runs.c.run_id == run.run_id)):
                return  # an earlier attempt did work
            if previous is not None:
                await _end_run(db, previous)
            # Whatever still claims to run was left behind by a backend that died, or by one that
            # is still alive: that one finds out at its next commit, and stops.
            left_behind = await db.scalars(
                select(t.runs.c.run_id).where(t.runs.c.status == "RUNNING")
            )
            reason = "the backend stopped without ending the run, or another one took over"
            for run_id in left_behind.all():
                await _end_run(db, RunEnd(run_id, "INTERRUPTED", reason))
            await db.execute(
                insert(t.runs).values(
                    run_id=run.run_id,
                    scenario_id=run.scenario_id,
                    seed=run.seed,
                    config_version=run.config_version,
                    status="RUNNING",
                    started_at=datetime.fromisoformat(run.started_at_utc),
                )
            )
            await _to_outbox(db, run.run_id, 0, run_payload(run))
        self._projected = {}

    async def commit_step(self, run: RunInfo, record: StepRecord, floor: FloorSnapshot) -> None:
        frame = record.frame
        sequence = frame.sequence
        payload = step_payload(record, self._projected)
        summary = {
            "production": build_production(record).model_dump(mode="json"),
            "downtime_s": {a: tags.downtime_s for a, tags in frame.tags.items()},
        }
        async with transaction(self._engine) as db:
            # Only the step right after the last one can be added, and only to an active run.
            # That makes a repeated commit harmless, and keeps a second backend out.
            result = await db.execute(
                update(t.runs)
                .where(
                    t.runs.c.run_id == run.run_id,
                    t.runs.c.status == "RUNNING",
                    t.runs.c.last_sequence == sequence - 1,
                )
                .values(
                    last_sequence=sequence, simulated_time=frame.simulated_time, summary=summary
                )
            )
            if result.rowcount == 1:
                await self._insert_step(db, run, record, floor)
                if payload is not None:
                    await _to_outbox(db, run.run_id, sequence, payload)
            else:
                await _check_already_committed(db, run.run_id, sequence)
        self._projected = machine_keys(record)

    async def _insert_step(
        self, db: AsyncConnection, run: RunInfo, record: StepRecord, floor: FloorSnapshot
    ) -> None:
        frame, twin = record.frame, record.twin
        step = {
            "run_id": run.run_id,
            "sequence": frame.sequence,
            "simulated_time": frame.simulated_time,
        }
        await db.execute(
            insert(t.readings),
            [
                {
                    **step,
                    "sensor_id": r.sensor_id,
                    "value": r.value,
                    "quality": str(r.quality),
                    "sampled_at": r.sampled_at,
                    "expected": expected_value(record, r.sensor_id),
                }
                for r in frame.readings.values()
            ],
        )
        await db.execute(
            insert(t.asset_states),
            [
                {
                    **step,
                    "asset_id": asset_id,
                    "operating_state": str(tags.operating_state),
                    "health": str(twin.assets[asset_id].health) if twin else "UNKNOWN",
                    "speed_setpoint_ratio": tags.speed_setpoint_ratio,
                    "speed_actual_ratio": tags.speed_actual_ratio,
                    "load": tags.load,
                    "power_w": tags.power_w,
                    "coolant_boost": tags.coolant_boost,
                    "downtime_s": tags.downtime_s,
                    "energy_kwh": tags.energy_kwh,
                }
                for asset_id, tags in frame.tags.items()
            ],
        )
        if record.events:
            rows = []
            for event in build_events(record):
                row = event.model_dump(mode="json")
                row["simulated_time"] = row.pop("simulated_time_s")
                row["recorded_at"] = datetime.fromisoformat(row.pop("recorded_at_utc"))
                rows.append(row)
            await db.execute(insert(t.events), rows)
        await _insert_commands(db, record.commands, step)
        for change in record.events:
            if isinstance(change.payload, WorkOrderChanged):
                await _save_work_order(db, change.payload, run.run_id, frame.sequence)
        if record.events or frame.sequence % SNAPSHOT_EVERY_STEPS == 1:
            snapshot = self._builder.snapshot(run, record, floor).model_dump(mode="json")
            await db.execute(insert(t.snapshots).values(**step, snapshot=snapshot))

    async def end_run(self, end: RunEnd) -> None:
        async with transaction(self._engine) as db:
            await _end_run(db, end)


async def _check_already_committed(db: AsyncConnection, run_id: str, sequence: int) -> None:
    query = select(t.runs.c.status, t.runs.c.last_sequence).where(t.runs.c.run_id == run_id)
    row = (await db.execute(query)).one_or_none()
    if row is None or row.status != "RUNNING":
        raise RunTakenOver("another backend has started a run, so this one has stopped")
    if row.last_sequence != sequence:
        raise RuntimeError(f"step {sequence} doesn't follow step {row.last_sequence}")


async def _end_run(db: AsyncConnection, end: RunEnd) -> None:
    row = (
        await db.execute(
            update(t.runs)
            .where(t.runs.c.run_id == end.run_id, t.runs.c.status == "RUNNING")
            .values(status=end.status, end_reason=end.reason, ended_at=func.now())
            .returning(t.runs.c.last_sequence, t.runs.c.simulated_time)
        )
    ).one_or_none()
    if row is None:
        await _add_dropped_commands(db, end)
        return
    at = {
        "run_id": end.run_id,
        "sequence": row.last_sequence,
        "simulated_time": row.simulated_time,
    }
    await _insert_commands(db, end.dropped_commands, at)
    await _to_outbox(db, end.run_id, row.last_sequence, run_end_payload(end.status))


async def _add_dropped_commands(db: AsyncConnection, end: RunEnd) -> None:
    """To a run that has ended, such as by a takeover. What is already known stays as it is."""
    query = select(t.runs.c.last_sequence, t.runs.c.simulated_time)
    row = (await db.execute(query.where(t.runs.c.run_id == end.run_id))).one_or_none()
    if row is None:
        return
    ids = [c.command_id for c in end.dropped_commands]
    c = t.commands.c
    known = await db.scalars(
        select(c.command_id).where(c.run_id == end.run_id, c.command_id.in_(ids))
    )
    stored = set(known.all())
    await _insert_commands(
        db,
        tuple(one for one in end.dropped_commands if one.command_id not in stored),
        {
            "run_id": end.run_id,
            "sequence": row.last_sequence,
            "simulated_time": row.simulated_time,
        },
    )


async def _insert_commands(
    db: AsyncConnection, records: tuple[CommandRecord, ...], at: dict[str, Any]
) -> None:
    if not records:
        return
    await db.execute(
        insert(t.commands),
        [
            {
                **at,
                "command_id": c.command_id,
                "origin": str(c.origin),
                "action": c.action,
                "asset_id": c.asset_id,
                "parameters": c.parameters,
                "status": str(c.status),
                "reason": c.reason,
            }
            for c in records
        ],
    )


async def _save_work_order(
    db: AsyncConnection, change: WorkOrderChanged, run_id: str, sequence: int
) -> None:
    o = change.work_order
    values = {
        "run_id": run_id,
        "work_order_id": o.work_order_id,
        "episode_id": o.episode_id,
        "asset_id": o.asset_id,
        "priority": str(o.priority),
        "status": str(o.status),
        "required_skill": o.required_skill,
        "reason": o.reason,
        "suspected_cause": o.suspected and str(o.suspected),
        "confirmed_causes": [str(c) for c in o.confirmed_causes],
        "repaired_causes": [str(c) for c in o.repaired_causes],
        "engineer_id": o.engineer_id,
        "created_at": o.created_at,
        "updated_at": o.updated_at,
        "sequence": sequence,
    }
    key = ("run_id", "work_order_id")
    statement = upsert(t.work_orders).values(values)
    changes = {name: statement.excluded[name] for name in values if name not in key}
    await db.execute(statement.on_conflict_do_update(index_elements=key, set_=changes))


async def _to_outbox(db: AsyncConnection, run_id: str, sequence: int, payload: Payload) -> None:
    await db.execute(
        insert(t.graph_outbox).values(run_id=run_id, sequence=sequence, payload=payload)
    )
