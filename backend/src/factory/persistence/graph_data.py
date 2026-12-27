"""Read the committed facts needed by the extended graph projection.

Raw telemetry is read from the retained tables. The permanent graph outbox remains small,
and rebuilding the graph observes the same retention as PostgreSQL.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from . import tables as t

Row = dict[str, Any]


@dataclass(frozen=True, slots=True)
class GraphRun:
    run_id: str
    last_sequence: int
    simulated_time: float
    ended_at_utc: str | None
    summary: Row
    readings_from: int | None
    states_from: int | None
    last_snapshot: int | None

    def time_at(self, sequence: int) -> float:
        # The simulation clock advances by a fixed duration per step, including old runs
        # whose configuration or raw telemetry has since been replaced.
        if self.last_sequence == 0:
            return 0.0
        if sequence == self.last_sequence:
            return self.simulated_time
        return (self.simulated_time / self.last_sequence) * sequence


@dataclass(frozen=True, slots=True)
class GraphData:
    run: GraphRun
    through: int
    readings: list[Row]
    states: list[Row]
    events: list[Row]
    metrics: list[Row]
    snapshot: Row | None
    production: Row | None


async def graph_runs(db: AsyncConnection) -> list[GraphRun]:
    """The committed frontier and retained-history bounds for each run, in one snapshot."""
    r = t.runs.c
    first_reading = select(func.min(t.readings.c.sequence)).where(t.readings.c.run_id == r.run_id)
    first_state = select(func.min(t.asset_states.c.sequence)).where(
        t.asset_states.c.run_id == r.run_id
    )
    last_snapshot = select(func.max(t.snapshots.c.sequence)).where(t.snapshots.c.run_id == r.run_id)
    query = select(
        r.run_id,
        r.last_sequence,
        r.simulated_time,
        r.ended_at,
        r.summary,
        first_reading.scalar_subquery().label("readings_from"),
        first_state.scalar_subquery().label("states_from"),
        last_snapshot.scalar_subquery().label("last_snapshot"),
    ).order_by(r.started_at, r.run_id)
    return [
        GraphRun(
            row.run_id,
            row.last_sequence,
            row.simulated_time,
            row.ended_at.isoformat() if row.ended_at else None,
            row.summary,
            row.readings_from,
            row.states_from,
            row.last_snapshot,
        )
        for row in (await db.execute(query)).all()
    ]


async def graph_data(db: AsyncConnection, run: GraphRun, after: int, through: int) -> GraphData:
    """Facts through the same committed step as the ordinary graph nodes.

    History is incremental, while latest-state records come from the authoritative row or
    snapshot at the frontier. The run summary retains final downtime and production even
    after the raw telemetry has expired.
    """
    reading = t.readings.c
    readings = await _rows(
        db,
        select(t.readings).where(
            reading.run_id == run.run_id, reading.sequence > after, reading.sequence <= through
        ),
    )
    state = t.asset_states.c
    states = await _rows(
        db,
        select(t.asset_states).where(
            state.run_id == run.run_id, state.sequence > after, state.sequence <= through
        ),
    )
    event = t.events.c
    events = await _rows(
        db,
        select(t.events).where(
            event.run_id == run.run_id, event.sequence > after, event.sequence <= through
        ),
    )
    metrics = [row for row in states if row["sequence"] == through]
    if not metrics and through == after and through > 0:
        metrics = await _rows(
            db, select(t.asset_states).where(state.run_id == run.run_id, state.sequence == through)
        )
    if not metrics and through == run.last_sequence:
        metrics = [
            {
                "run_id": run.run_id,
                "asset_id": asset_id,
                "sequence": through,
                "simulated_time": run.simulated_time,
                "downtime_s": downtime,
            }
            for asset_id, downtime in run.summary.get("downtime_s", {}).items()
        ]
    snap = t.snapshots.c
    snapshot = await db.scalar(
        select(snap.snapshot)
        .where(snap.run_id == run.run_id, snap.sequence <= through)
        .order_by(snap.sequence.desc())
        .limit(1)
    )
    production = None
    if through == run.last_sequence and "production" in run.summary:
        production = {
            **run.summary["production"],
            "sequence": through,
            "simulated_time": run.simulated_time,
        }
    elif snapshot is not None:
        production = {
            **snapshot["production"],
            "sequence": snapshot["sequence"],
            "simulated_time": snapshot["simulated_time_s"],
        }
    return GraphData(run, through, readings, states, events, metrics, snapshot, production)


async def _rows(db: AsyncConnection, query: Any) -> list[Row]:
    return [dict(row) for row in (await db.execute(query)).mappings()]
