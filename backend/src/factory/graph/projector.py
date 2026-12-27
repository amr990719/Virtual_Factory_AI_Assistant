"""Copies the outbox into Neo4j, behind the simulation and never in its way.

Every entry may be applied more than once: after a crash between the graph's commit and the mark in
the outbox, the same batch comes again. So all writes are idempotent. Nodes that change keep the
number of the outbox entry that changed them last (`version`), and ignore older entries.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from itertools import takewhile
from typing import Any, LiteralString

from neo4j import AsyncDriver, AsyncManagedTransaction, AsyncSession, Record
from neo4j.exceptions import DriverError, Neo4jError

from factory.contract.models import ProjectionStatus
from factory.domain.config import FactoryConfig
from factory.persistence.graph_data import GraphRun
from factory.persistence.projection import (
    Backlog,
    LockedOutbox,
    Outbox,
    OutboxEntry,
    ProjectionBusy,
)
from factory.runtime.store import StoreUnavailable

from . import coverage
from .schema import MARKER_LABEL, RUN_LABELS, TOPOLOGY_LABELS, create_constraints, seed

log = logging.getLogger(__name__)

DATABASE = "neo4j"
BATCH = 200
COVERAGE_STEPS = 200
SCHEMA_VERSION = 3
# The controls don't ask an operator for a reason. An empty one would leave "why?" without a word,
# and any other text would be read as the operator's motive.
OPERATOR_REASON = "an operator's command: no reason is stored"
CHECK_EVERY_S = 1.0
RETRY_FIRST_S = 1.0
RETRY_LONGEST_S = 15.0
PATIENCE_S = 0.5  # a batch of another projector takes less, a rebuild may take minutes
REBUILDING = "the graph is being rebuilt"

RUNS: LiteralString = """
UNWIND $rows AS row
MERGE (r:SimulationRun {run_id: row.run_id}) ON CREATE SET r.version = 0
WITH r, row WHERE r.version < row.version
SET r += row.fields, r.version = row.version
"""
MACHINE_STATES: LiteralString = """
UNWIND $rows AS row
MATCH (r:SimulationRun {run_id: row.run_id})
MATCH (m:Machine {id: row.asset_id})
MERGE (s:MachineState {run_id: row.run_id, asset_id: row.asset_id}) ON CREATE SET s.version = 0
MERGE (s)-[:STATE_OF]->(m)
MERGE (s)-[:IN_RUN]->(r)
WITH s, row WHERE s.version < row.version
SET s += row.fields, s.version = row.version
"""
ALERTS_RAISED: LiteralString = """
UNWIND $rows AS row
MATCH (r:SimulationRun {run_id: row.run_id})
MATCH (m:Machine {id: row.asset_id})
MERGE (a:Alert {run_id: row.run_id, alert_id: row.alert_id})
ON CREATE SET a += row.fields, a.active = true, a.version = row.version
MERGE (a)-[:AFFECTS]->(m)
MERGE (a)-[:IN_RUN]->(r)
WITH a, row
UNWIND row.sensor_ids AS sensor_id
MATCH (s:Sensor {id: sensor_id})
MERGE (a)-[:RAISED_BY]->(s)
"""
SUSPECTED_CAUSES: LiteralString = """
UNWIND $rows AS row
MATCH (a:Alert {run_id: row.run_id, alert_id: row.alert_id})
MATCH (f:FailureMode {id: row.suspected_cause})
MERGE (a)-[:SUSPECTED_CAUSE]->(f)
"""
ALERTS_CLEARED: LiteralString = """
UNWIND $rows AS row
MATCH (a:Alert {run_id: row.run_id, alert_id: row.alert_id})
WHERE a.version <= row.version
SET a.active = false, a.cleared_at = row.simulated_time, a.clear_reason = row.reason,
    a.version = row.version
"""
CONTROL_ACTIONS: LiteralString = """
UNWIND $rows AS row
MATCH (r:SimulationRun {run_id: row.run_id})
MATCH (m:Machine {id: row.asset_id})
MERGE (c:ControlAction {run_id: row.run_id, command_id: row.command_id})
ON CREATE SET c += row.fields, c.rejected = false, c.version = row.version
MERGE (c)-[:TARGETS]->(m)
MERGE (c)-[:IN_RUN]->(r)
WITH row, c WHERE row.alert_id IS NOT NULL
MATCH (a:Alert {run_id: row.run_id, alert_id: row.alert_id})
MERGE (c)-[:TRIGGERED_BY]->(a)
"""
# Applied after CONTROL_ACTIONS: the rejection may come in the same entry as the decision.
CONTROL_REJECTED: LiteralString = """
UNWIND $rows AS row
MATCH (c:ControlAction {run_id: row.run_id, command_id: row.command_id})
WHERE c.version <= row.version
SET c.rejected = true, c.rejection = row.rejection, c.version = row.version
"""
WORK_ORDERS: LiteralString = """
UNWIND $rows AS row
MATCH (r:SimulationRun {run_id: row.run_id})
MATCH (m:Machine {id: row.asset_id})
MERGE (w:WorkOrder {run_id: row.run_id, work_order_id: row.work_order_id})
ON CREATE SET w.version = 0
MERGE (w)-[:FOR_MACHINE]->(m)
MERGE (w)-[:IN_RUN]->(r)
WITH w, row WHERE w.version < row.version
SET w += row.fields, w.version = row.version
"""
# For these, $rows has only the latest entry of each work order.
UNASSIGN: LiteralString = """
UNWIND $rows AS row
MATCH (w:WorkOrder {run_id: row.run_id, work_order_id: row.work_order_id})
MATCH (w)-[old:ASSIGNED_TO]->(e:Engineer)
WHERE w.version = row.version AND (row.engineer_id IS NULL OR e.id <> row.engineer_id)
DELETE old
"""
ASSIGN: LiteralString = """
UNWIND $rows AS row
MATCH (w:WorkOrder {run_id: row.run_id, work_order_id: row.work_order_id})
WHERE w.version = row.version
MATCH (e:Engineer {id: row.engineer_id})
MERGE (w)-[:ASSIGNED_TO]->(e)
"""
CONFIRMED_CAUSES: LiteralString = """
UNWIND $rows AS row
UNWIND row.confirmed_causes AS cause
MATCH (w:WorkOrder {run_id: row.run_id, work_order_id: row.work_order_id})
MATCH (f:FailureMode {id: cause})
MERGE (w)-[:CONFIRMED_CAUSE]->(f)
WITH w, f
MATCH (w)-[:FOR_MACHINE]->(:Machine)-[:HAS_COMPONENT]->(c:Component)-[:CAN_FAIL_WITH]->(f)
MERGE (w)-[:REPAIRS]->(c)
"""
ADDRESSES: LiteralString = """
UNWIND $rows AS row
MATCH (w:WorkOrder {run_id: row.run_id, episode_id: row.episode_id})
MATCH (a:Alert {run_id: row.run_id, episode_id: row.episode_id})
MERGE (w)-[:ADDRESSES]->(a)
"""
MARK: LiteralString = """
MERGE (p:ProjectionMarker {id: 'projection'})
SET p.store_id = $store_id, p.last_outbox_id = $last_outbox_id, p.schema_version = $schema_version
"""
READ_MARK: LiteralString = """
MATCH (p:ProjectionMarker {id: 'projection'})
RETURN p.store_id AS store_id, p.last_outbox_id AS last_outbox_id,
       p.schema_version AS schema_version,
       EXISTS { (:Factory {config_version: $config_version}) } AS same_config
"""

# Set as relationships, so they are not repeated as properties.
RELATED = {"sensor_ids", "suspected_cause", "alert_id", "engineer_id"}
KEYS = {
    "alerts_raised": {"alert_id"},
    "control_actions": {"command_id"},
    "work_orders": {"work_order_id"},
}

Row = dict[str, Any]


def flatten(entries: Sequence[OutboxEntry]) -> dict[str, list[Row]]:
    """The entries' contents by section, oldest first, as rows for UNWIND."""
    sections: dict[str, list[Row]] = {}
    for entry in entries:
        base = {"run_id": entry.run_id, "version": entry.outbox_id}
        for section, content in entry.payload.items():
            for item in content if isinstance(content, list) else [content]:
                hidden = RELATED - KEYS.get(section, set())
                fields = {k: v for k, v in item.items() if k not in hidden}
                sections.setdefault(section, []).append({**item, **base, "fields": fields})
    return sections


def _operator_reason(action: Row) -> Row:
    """Also for entries of older versions, which stored a text of their own."""
    if action["origin"] != "OPERATOR":
        return action
    return {**action, "fields": {**action["fields"], "reason": OPERATOR_REASON}}


async def apply(tx: AsyncManagedTransaction, entries: Sequence[OutboxEntry]) -> None:
    """Runs (and may be rerun) within one graph transaction."""
    sections = flatten(entries)

    async def run(statement: LiteralString, rows: list[Row]) -> None:
        if rows:
            await (await tx.run(statement, rows=rows)).consume()

    raised = sections.get("alerts_raised", [])
    orders = sections.get("work_orders", [])
    latest = list({(o["run_id"], o["work_order_id"]): o for o in orders}.values())
    await run(RUNS, sections.get("run", []))
    await run(MACHINE_STATES, sections.get("machine_states", []))
    await run(ALERTS_RAISED, raised)
    await run(SUSPECTED_CAUSES, [a for a in raised if a["suspected_cause"]])
    await run(ALERTS_CLEARED, sections.get("alerts_cleared", []))
    actions = [_operator_reason(a) for a in sections.get("control_actions", [])]
    await run(CONTROL_ACTIONS, actions)
    await run(CONTROL_REJECTED, sections.get("control_rejected", []))
    await run(WORK_ORDERS, orders)
    await run(UNASSIGN, latest)
    await run(ASSIGN, [o for o in latest if o["engineer_id"]])
    await run(CONFIRMED_CAUSES, [o for o in latest if o["confirmed_causes"]])
    episodes = {(x["run_id"], x["episode_id"]) for x in [*raised, *latest]}
    await run(ADDRESSES, [{"run_id": r, "episode_id": e} for r, e in sorted(episodes)])


class GraphReplaced(Exception):
    """The graph isn't the one that this projector has filled so far."""


class Projector:
    def __init__(self, driver: AsyncDriver, outbox: Outbox, config: FactoryConfig) -> None:
        self.status = ProjectionStatus(
            available=False,
            run_id=None,
            projected_sequence=None,
            lag_steps=None,
            lag_wall_s=0.0,
            pending_changes=0,
            updated_at_utc=None,
            error="not connected yet",
        )
        self.last_projected = 0  # an outbox number, as of `status`
        self._driver = driver
        self._outbox = outbox
        self._config = config
        self._ready = False
        self._rebuilding = False
        self._progress: dict[str, coverage.Progress] = {}
        self._coverage_pending = 0
        self._changed = asyncio.Event()

    def notify(self) -> None:
        """Something new may be in the outbox."""
        self._changed.set()

    async def run(self) -> None:
        """Until cancelled. Failures are shown in the status and retried."""
        delay, contact = RETRY_FIRST_S, 0.0
        while True:
            self._changed.clear()
            try:
                if not self._ready:
                    await self.prepare(PATIENCE_S)
                count = await self.project_batch(PATIENCE_S)
                if count:
                    contact = time.monotonic()
                elif time.monotonic() - contact >= CHECK_EVERY_S:
                    await self._check_graph()  # a quiet run must not hide an outage
                    contact = time.monotonic()
                if self.status.error is not None:
                    log.info("the graph projection works")
                await self._update_status(None)
            except GraphReplaced:
                self._ready = False  # so it is rebuilt now
                continue
            except ProjectionBusy:
                if self.status.error != REBUILDING:
                    log.info("another process is working on the graph")
                await self._update_status(REBUILDING)
                continue
            except Exception as error:  # whatever it is, the simulation doesn't depend on it
                expected = isinstance(error, (Neo4jError, DriverError, StoreUnavailable, OSError))
                reason = " ".join([f"{type(error).__name__}:", *str(error).splitlines()[:1]])
                if reason != self.status.error:
                    log.warning("the graph projection waits: %s", reason, exc_info=not expected)
                self._ready = False
                await self._update_status(reason)
                await asyncio.sleep(delay)
                delay = min(2 * delay, RETRY_LONGEST_S)
                continue
            delay = RETRY_FIRST_S
            if count < BATCH:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._changed.wait(), CHECK_EVERY_S)

    def _session(self) -> AsyncSession:
        return self._driver.session(database=DATABASE)

    async def _check_graph(self) -> None:
        async with self._session() as session, self._outbox.exclusively(PATIENCE_S) as outbox:
            projected, store_id = await outbox.last_projected(), await outbox.store_id()
            if not _belongs(await self._read_mark(session), store_id, projected):
                raise GraphReplaced

    async def _read_mark(self, graph: AsyncSession | AsyncManagedTransaction) -> Record | None:
        return await (await graph.run(READ_MARK, config_version=self._config.version)).single()

    async def prepare(self, patience_s: float | None = None) -> None:
        """Constraints and topology, and a rebuild if the graph doesn't belong to this outbox."""
        async with self._session() as session, self._outbox.exclusively(patience_s) as outbox:
            await create_constraints(session)
            mark = await self._read_mark(session)
            projected, store_id = await outbox.last_projected(), await outbox.store_id()
            runs = {run.run_id: run for run in await outbox.runs_for_graph()}
            known = await coverage.progress(session)
            if mark is None:
                stale = projected > 0 or await _has_runs(session)
            else:
                stale = not (_belongs(mark, store_id, projected) and mark["same_config"])
            if not stale:
                stale = any(
                    key not in runs
                    or cursor.sequence > runs[key].last_sequence
                    or _retention_went_backwards(cursor, runs[key])
                    for key, cursor in known.items()
                )
            if not stale:
                for run_id in runs.keys() - known.keys():
                    if await outbox.first_pending_after(run_id, 0) != 0:
                        stale = True  # a run's start was marked, but its node is missing
                        break
            if stale:
                log.warning("the graph doesn't match the database and will be rebuilt")
                await self._rebuild(session, outbox)
            else:
                await seed(session, self._config)
                if mark is None:
                    await self._mark(session, store_id, 0)
            self._progress = await coverage.progress(session)
            self._coverage_pending = _pending_steps(self._progress, runs.values())
        self._ready = True

    async def rebuild(self) -> int:
        """Empty the graph and queue everything again. Returns the number of entries queued."""
        async with self._session() as session, self._outbox.exclusively() as outbox:
            await create_constraints(session)
            count = await self._rebuild(session, outbox)
        await self._update_status(None)
        self.notify()
        return count

    async def _rebuild(self, session: AsyncSession, outbox: LockedOutbox) -> int:
        self._rebuilding = True
        try:
            await self._update_status(None)
            # The marker goes first. If this is interrupted, every projector sees that it's missing,
            # or too old if only the outbox's transaction failed, and starts again.
            # Remove individual history records before their high-degree run and sensor nodes.
            for label in (MARKER_LABEL, *reversed(RUN_LABELS), *TOPOLOGY_LABELS):
                await _delete_all(session, label)
            await seed(session, self._config)
            count = await outbox.replay_everything()
            await self._mark(session, await outbox.store_id(), 0)
            self._progress = {}
            self._coverage_pending = count
            return count
        finally:
            self._rebuilding = False

    async def _mark(self, session: AsyncSession, store_id: str, last_outbox_id: int) -> None:
        result = await session.run(
            MARK, store_id=store_id, last_outbox_id=last_outbox_id, schema_version=SCHEMA_VERSION
        )
        await result.consume()

    async def project_batch(self, patience_s: float | None = None) -> int:
        """Advance one run by a bounded step range, with its durable outbox prefix.

        Quiet steps still advance the graph clock and telemetry. Both the extended data and the
        durable changes reach Neo4j in the same transaction. The outbox remains the durable
        change log, and projecting retained raw history never copies it into that log.
        """
        async with self._outbox.exclusively(patience_s) as outbox:
            pending = await outbox.pending(BATCH + 1)
            projected, store_id = await outbox.last_projected(), await outbox.store_id()
            runs = {r.run_id: r for r in await outbox.runs_for_graph()}
            async with self._session() as session:
                if not _belongs(await self._read_mark(session), store_id, projected):
                    raise GraphReplaced
                known = await coverage.progress(session)
                if any(
                    key not in runs or value.sequence > runs[key].last_sequence
                    for key, value in known.items()
                ):
                    raise GraphReplaced
                run = (
                    runs[pending[0].run_id]
                    if pending
                    else next(
                        (
                            r
                            for r in runs.values()
                            if not known.get(r.run_id, coverage.Progress()).complete(r)
                        ),
                        None,
                    )
                )
                if run is None:
                    self._progress, self._coverage_pending = known, 0
                    return 0
                previous = known.get(run.run_id, coverage.Progress())
                if _retention_went_backwards(previous, run):
                    raise GraphReplaced
                goal = _coverage_goal(previous, run)
                entries: Sequence[OutboxEntry] = list(
                    takewhile(
                        lambda e: e.run_id == run.run_id and e.sequence <= goal, pending[:BATCH]
                    )
                )
                if len(entries) == BATCH and len(pending) > BATCH:
                    next_entry = pending[BATCH]
                    if (next_entry.run_id, next_entry.sequence) == (
                        run.run_id,
                        entries[-1].sequence,
                    ):
                        entries = await outbox.pending_through_step(
                            run.run_id, entries[-1].sequence
                        )
                if run.run_id not in known and not any(
                    "scenario_id" in e.payload.get("run", {}) for e in entries
                ):
                    raise GraphReplaced  # the durable start record must create the run
                last = entries[-1].outbox_id if entries else projected
                first_waiting = await outbox.first_pending_after(run.run_id, last)
                through = max(
                    previous.sequence,
                    min(goal, first_waiting - 1 if first_waiting is not None else goal),
                )
                data = await outbox.data_for_graph(run, previous.sequence, through)
                await coverage.prune(session, run, previous)

                async def work(tx: AsyncManagedTransaction) -> coverage.Progress:
                    if not _belongs(await self._read_mark(tx), store_id, projected):
                        raise GraphReplaced
                    await apply(tx, entries)
                    advanced = await coverage.apply_data(tx, data, previous)
                    if entries:
                        mark = await tx.run(
                            MARK,
                            store_id=store_id,
                            last_outbox_id=last,
                            schema_version=SCHEMA_VERSION,
                        )
                        await mark.consume()
                    return advanced

                known[run.run_id] = await session.execute_write(work)
            if entries:
                await outbox.mark_projected(entries)
            self._progress = known
            self._coverage_pending = _pending_steps(known, runs.values())
        if self._coverage_pending:
            return BATCH  # continue immediately during a rebuild or a telemetry catch-up
        return max(1, len(entries))

    async def _update_status(self, error: str | None) -> None:
        try:
            backlog = await self._outbox.backlog()
        except StoreUnavailable as failure:
            problem = error or f"PostgreSQL: {failure}"
            self.status = self.status.model_copy(update={"available": False, "error": problem})
            return
        if self._rebuilding:
            error = error or REBUILDING
        status = projection_status(backlog, error)
        if backlog.run_id is not None:
            cursor = self._progress.get(backlog.run_id, coverage.Progress()).sequence
            projected = status.projected_sequence
            complete = None if projected is None or cursor < 0 else min(projected, cursor)
            status = status.model_copy(
                update={
                    "projected_sequence": complete,
                    "lag_steps": None
                    if complete is None
                    else backlog.committed_sequence - complete,
                }
            )
        # A step with an episode change is also a telemetry step. Use the larger backlog
        # instead of counting both as separate pending changes.
        status = status.model_copy(
            update={
                "pending_changes": max(
                    status.pending_changes,
                    self._coverage_pending,
                    status.lag_steps or 0,
                )
            }
        )
        if error == REBUILDING:  # the outbox doesn't know yet that the graph is empty
            status = status.model_copy(update={"projected_sequence": None, "lag_steps": None})
        self.status, self.last_projected = status, backlog.last_projected


def projection_status(backlog: Backlog, error: str | None) -> ProjectionStatus:
    projected: int | None = None
    if backlog.run_id is not None:
        first = backlog.first_pending_sequence
        projected = backlog.committed_sequence if first is None else first - 1
        if projected < 0:
            projected = None  # not even the run itself is in the graph yet
    age = 0.0
    if backlog.oldest_pending_at is not None:
        age = max(0.0, (backlog.checked_at - backlog.oldest_pending_at).total_seconds())
    return ProjectionStatus(
        available=error is None,
        run_id=backlog.run_id,
        projected_sequence=projected,
        lag_steps=None if projected is None else backlog.committed_sequence - projected,
        lag_wall_s=round(age, 3),
        pending_changes=backlog.pending,
        updated_at_utc=datetime.now(UTC).isoformat(timespec="milliseconds"),
        error=error,
    )


def _belongs(mark: Record | None, store_id: str, projected: int) -> bool:
    """Whether the graph has everything that the outbox says is in it."""
    return (
        mark is not None
        and mark["schema_version"] == SCHEMA_VERSION
        and mark["store_id"] == store_id
        and mark["last_outbox_id"] >= projected
    )


def _coverage_goal(previous: coverage.Progress, run: GraphRun) -> int:
    """Jump across pruned raw history, otherwise work in bounded batches of steps."""
    retained = min(
        (n for n in (run.readings_from, run.states_from) if n is not None),
        default=run.last_sequence + 1,
    )
    return min(run.last_sequence, max(previous.sequence + COVERAGE_STEPS, retained - 1))


def _pending_steps(known: dict[str, coverage.Progress], runs: Iterable[GraphRun]) -> int:
    total = 0
    for run in runs:
        previous = known.get(run.run_id, coverage.Progress())
        if not previous.complete(run):
            total += max(1, run.last_sequence - previous.sequence)
    return total


def _retention_went_backwards(previous: coverage.Progress, run: GraphRun) -> bool:
    return any(
        old is not None and new is not None and new < old
        for old, new in (
            (previous.readings_from, run.readings_from),
            (previous.states_from, run.states_from),
        )
    )


async def _has_runs(session: AsyncSession) -> bool:
    result = await session.run("MATCH (r:SimulationRun) RETURN r.run_id LIMIT 1")
    return await result.single() is not None


async def _delete_all(session: AsyncSession, label: str) -> None:
    """In portions, so that a large graph doesn't need one huge transaction."""
    while True:
        result = await session.run(
            "MATCH (n) WHERE $label IN labels(n) "
            "WITH n LIMIT 5000 DETACH DELETE n RETURN count(*) AS deleted",
            label=label,
        )
        record = await result.single(strict=True)
        if record["deleted"] == 0:
            return
