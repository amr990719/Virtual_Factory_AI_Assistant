"""Project committed histories and latest operational facts into the knowledge graph.

The cursor on SimulationRun advances with the ordinary outbox changes in one transaction.
Readings and historical machine states follow PostgreSQL's retained data. All other latest
facts carry the sequence of their source row or snapshot.
"""

from dataclasses import dataclass
from typing import LiteralString

from neo4j import AsyncManagedTransaction, AsyncSession

from factory.persistence.graph_data import GraphData, GraphRun, Row

READ_PROGRESS: LiteralString = """
MATCH (r:SimulationRun)
RETURN r.run_id AS run_id, r.last_sequence AS sequence, r.ended_at_utc AS ended_at_utc,
       r.readings_from_sequence AS readings_from, r.states_from_sequence AS states_from,
       r.snapshot_sequence AS snapshot_sequence
"""
RUN_PROGRESS: LiteralString = """
MATCH (r:SimulationRun {run_id: $run_id})
WHERE coalesce(r.last_sequence, -1) <= $sequence
SET r.last_sequence = $sequence, r.simulated_time = $simulated_time,
    r.ended_at_utc = CASE WHEN r.status <> 'RUNNING' THEN $ended_at_utc ELSE null END,
    r.readings_from_sequence = $readings_from, r.readings_from_s = $readings_from_s,
    r.states_from_sequence = $states_from, r.states_from_s = $states_from_s,
    r.snapshot_sequence = $snapshot_sequence
RETURN r.ended_at_utc AS ended_at_utc
"""
READINGS: LiteralString = """
UNWIND $rows AS row
MATCH (r:SimulationRun {run_id: row.run_id})
MATCH (s:Sensor {id: row.sensor_id})
MERGE (n:SensorReading {run_id: row.run_id, sensor_id: row.sensor_id, sequence: row.sequence})
SET n += row
MERGE (n)-[:READING_OF]->(s)
MERGE (n)-[:IN_RUN]->(r)
"""
STATE_HISTORY: LiteralString = """
UNWIND $rows AS row
MATCH (r:SimulationRun {run_id: row.run_id})
MATCH (m:Machine {id: row.asset_id})
MERGE (n:MachineStateHistory {run_id: row.run_id, asset_id: row.asset_id, sequence: row.sequence})
SET n += row
MERGE (n)-[:STATE_OF]->(m)
MERGE (n)-[:IN_RUN]->(r)
"""
METRICS: LiteralString = """
UNWIND $rows AS row
MATCH (r:SimulationRun {run_id: row.run_id})
MATCH (m:Machine {id: row.asset_id})
MERGE (n:MachineMetrics {run_id: row.run_id, asset_id: row.asset_id})
WITH n, row, r, m WHERE coalesce(n.sequence, -1) <= row.sequence
SET n = row
MERGE (n)-[:MEASURED_FOR]->(m)
MERGE (n)-[:IN_RUN]->(r)
"""
EVENTS: LiteralString = """
UNWIND $rows AS row
MATCH (r:SimulationRun {run_id: row.run_id})
MERGE (n:Event {run_id: row.run_id, event_id: row.event_id})
SET n += row
MERGE (n)-[:IN_RUN]->(r)
WITH n, row MATCH (m:Machine {id: row.asset_id})
MERGE (n)-[:OCCURRED_ON]->(m)
"""
EVENT_ALERTS: LiteralString = """
UNWIND $rows AS row
MATCH (n:Event {run_id: row.run_id, event_id: row.event_id})
MATCH (a:Alert {run_id: row.run_id, alert_id: row.alert_id})
MERGE (n)-[:ABOUT_ALERT]->(a)
"""
EVENT_ACTIONS: LiteralString = """
UNWIND $rows AS row
MATCH (n:Event {run_id: row.run_id, event_id: row.event_id})
MATCH (a:ControlAction {run_id: row.run_id, command_id: row.command_id})
MERGE (n)-[:ABOUT_ACTION]->(a)
"""
EVENT_ORDERS: LiteralString = """
UNWIND $rows AS row
MATCH (n:Event {run_id: row.run_id, event_id: row.event_id})
MATCH (w:WorkOrder {run_id: row.run_id, work_order_id: row.work_order_id})
MERGE (n)-[:ABOUT_ORDER]->(w)
"""
EVENT_ENGINEERS: LiteralString = """
UNWIND $rows AS row
MATCH (n:Event {run_id: row.run_id, event_id: row.event_id})
MATCH (e:Engineer {id: row.engineer_id})
MERGE (n)-[:INVOLVES_ENGINEER]->(e)
"""
PRODUCTION: LiteralString = """
MATCH (r:SimulationRun {run_id: $row.run_id})
MERGE (n:ProductionState {run_id: $row.run_id})
WITH n, r WHERE coalesce(n.sequence, -1) <= $row.sequence
SET n = $row
MERGE (n)-[:IN_RUN]->(r)
"""
ENGINEERS: LiteralString = """
UNWIND $rows AS row
MATCH (r:SimulationRun {run_id: row.run_id})
MATCH (e:Engineer {id: row.engineer_id})
MERGE (n:EngineerState {run_id: row.run_id, engineer_id: row.engineer_id})
SET n = row
MERGE (n)-[:STATE_OF]->(e)
MERGE (n)-[:IN_RUN]->(r)
"""
BUFFERS: LiteralString = """
UNWIND $rows AS row
MATCH (r:SimulationRun {run_id: row.run_id})
MERGE (n:BufferState {run_id: row.run_id, buffer_id: row.buffer_id})
SET n = row
MERGE (n)-[:IN_RUN]->(r)
"""
WORKPIECES: LiteralString = """
UNWIND $rows AS row
MATCH (r:SimulationRun {run_id: row.run_id})
MERGE (n:Workpiece {run_id: row.run_id, part_id: row.part_id})
SET n = row
MERGE (n)-[:IN_RUN]->(r)
WITH n, row OPTIONAL MATCH (n)-[old:HELD_BY]->() DELETE old
"""
WORKPIECE_MACHINES: LiteralString = """
UNWIND $rows AS row
MATCH (n:Workpiece {run_id: row.run_id, part_id: row.part_id})
MATCH (m:Machine {id: row.owner_id})
MERGE (n)-[:HELD_BY]->(m)
"""
WORKPIECE_BUFFERS: LiteralString = """
UNWIND $rows AS row
MATCH (n:Workpiece {run_id: row.run_id, part_id: row.part_id})
MATCH (b:BufferState {run_id: row.run_id, buffer_id: row.owner_id})
MERGE (n)-[:HELD_BY]->(b)
"""
DELETE_OLD_SNAPSHOT: LiteralString = """
MATCH (n:EngineerState|BufferState|Workpiece {run_id: $run_id})
WHERE n.sequence <> $sequence
DETACH DELETE n
"""
DELETE_EXPIRED_READINGS: LiteralString = """
MATCH (n:SensorReading {run_id: $run_id})
WHERE $first IS NULL OR n.sequence < $first
WITH n LIMIT 5000 DETACH DELETE n RETURN count(*) AS deleted
"""
DELETE_EXPIRED_STATES: LiteralString = """
MATCH (n:MachineStateHistory {run_id: $run_id})
WHERE $first IS NULL OR n.sequence < $first
WITH n LIMIT 5000 DETACH DELETE n RETURN count(*) AS deleted
"""


@dataclass(frozen=True, slots=True)
class Progress:
    sequence: int = -1
    readings_from: int | None = None
    states_from: int | None = None
    snapshot_sequence: int | None = None
    ended_at_utc: str | None = None

    def complete(self, run: GraphRun) -> bool:
        return (
            self.sequence == run.last_sequence
            and self.readings_from == run.readings_from
            and self.states_from == run.states_from
            and self.snapshot_sequence == run.last_snapshot
            and self.ended_at_utc == run.ended_at_utc
        )


async def progress(session: AsyncSession) -> dict[str, Progress]:
    return {
        row["run_id"]: Progress(
            -1 if row["sequence"] is None else row["sequence"],
            row["readings_from"],
            row["states_from"],
            row["snapshot_sequence"],
            row["ended_at_utc"],
        )
        async for row in await session.run(READ_PROGRESS)
    }


def _event(row: Row) -> Row:
    """Typed, queryable fields from the event payload, plus its full timeline identity."""
    value = {
        key: row[key]
        for key in (
            "run_id",
            "event_id",
            "asset_id",
            "event_type",
            "sequence",
            "simulated_time",
            "correlation_id",
            "summary",
        )
    }
    value["event_index"] = row["index"]
    value["recorded_at_utc"] = row["recorded_at"].isoformat()
    payload = row["payload"]
    for key in (
        "rule_id",
        "triggered",
        "value",
        "threshold",
        "held_s",
        "sensor_ids",
        "alert_id",
        "command_id",
        "action",
        "reason",
        "work_order_id",
        "engineer_id",
        "note",
        "progress",
        "failure_modes",
        "allowed",
        "outcome",
    ):
        if key in payload:
            value[key] = payload[key]
    if row["event_type"] == "AlertRaised":
        alert = payload["alert"]
        for key in (
            "alert_id",
            "rule_id",
            "value",
            "threshold",
            "expected",
            "kind",
            "severity",
            "basis",
            "unit",
            "sensor_ids",
        ):
            value[key] = alert.get(key)
    elif row["event_type"] == "HealthChanged":
        value.update(previous_health=payload["previous"], current_health=payload["current"])
    elif row["event_type"] == "WorkOrderChanged":
        order = payload["work_order"]
        value.update(
            work_order_id=order["work_order_id"],
            engineer_id=order.get("engineer_id"),
            work_order_status=order["status"],
            priority=order["priority"],
            reason=order["reason"],
        )
    elif row["event_type"] == "RestartEvaluated":
        value["failed_checks"] = [name for name, ok in payload["checks"].items() if not ok]
    return value


async def prune(session: AsyncSession, run: GraphRun, previous: Progress) -> None:
    """Discard expired history in small transactions, including an entire old run."""
    for statement, before, first in (
        (DELETE_EXPIRED_READINGS, previous.readings_from, run.readings_from),
        (DELETE_EXPIRED_STATES, previous.states_from, run.states_from),
    ):
        if before is None or before == first:
            continue
        while True:
            result = await session.run(statement, run_id=run.run_id, first=first)
            row = await result.single(strict=True)
            if row["deleted"] == 0:
                break


async def apply_data(tx: AsyncManagedTransaction, data: GraphData, previous: Progress) -> Progress:
    """Apply a committed step range with the durable changes in the same transaction."""
    run, through = data.run, data.through

    async def write(statement: LiteralString, rows: list[Row]) -> None:
        if rows:
            await (await tx.run(statement, rows=rows)).consume()

    await write(READINGS, data.readings)
    await write(STATE_HISTORY, data.states)
    await write(METRICS, data.metrics)
    events = [_event(row) for row in data.events]
    await write(EVENTS, events)
    for statement, key in (
        (EVENT_ALERTS, "alert_id"),
        (EVENT_ACTIONS, "command_id"),
        (EVENT_ORDERS, "work_order_id"),
        (EVENT_ENGINEERS, "engineer_id"),
    ):
        await write(statement, [row for row in events if row.get(key)])
    if data.production is not None:
        await (await tx.run(PRODUCTION, row={"run_id": run.run_id, **data.production})).consume()

    snapshot = data.snapshot
    sequence = snapshot["sequence"] if snapshot is not None else None
    if sequence != previous.snapshot_sequence:
        if snapshot is not None:
            at = {
                "run_id": run.run_id,
                "sequence": sequence,
                "simulated_time": snapshot["simulated_time_s"],
            }
            await write(ENGINEERS, [{**at, **row} for row in snapshot["engineers"]])
            await write(BUFFERS, [{**at, **row} for row in snapshot["buffers"]])
            parts = [{**at, **row} for row in snapshot["workpieces"]]
            await write(WORKPIECES, parts)
            await write(WORKPIECE_MACHINES, parts)
            await write(WORKPIECE_BUFFERS, parts)
        await (
            await tx.run(
                DELETE_OLD_SNAPSHOT,
                run_id=run.run_id,
                sequence=sequence if sequence is not None else -1,
            )
        ).consume()

    readings_from = (
        run.readings_from
        if run.readings_from is not None and run.readings_from <= through
        else None
    )
    states_from = (
        run.states_from if run.states_from is not None and run.states_from <= through else None
    )
    ended_at = run.ended_at_utc if through == run.last_sequence else None
    result = await tx.run(
        RUN_PROGRESS,
        run_id=run.run_id,
        sequence=through,
        simulated_time=run.time_at(through),
        ended_at_utc=ended_at,
        readings_from=readings_from,
        states_from=states_from,
        readings_from_s=run.time_at(readings_from) if readings_from is not None else None,
        states_from_s=run.time_at(states_from) if states_from is not None else None,
        snapshot_sequence=sequence,
    )
    record = await result.single(strict=True)
    return Progress(through, readings_from, states_from, sequence, record["ended_at_utc"])
