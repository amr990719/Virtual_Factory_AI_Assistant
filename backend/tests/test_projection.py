"""From the outbox in a real PostgreSQL to a real Neo4j. There is one graph: run one at a time."""

import asyncio
import contextlib
import dataclasses
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

import pytest
from neo4j import AsyncDriver
from sqlalchemy import make_url
from sqlalchemy.ext.asyncio import AsyncEngine

from ai_fixture import clear_graph
from factory.contract.build import SnapshotBuilder
from factory.domain.commands import SetSpeed, StopAsset
from factory.domain.config import FactoryConfig
from factory.graph import projector as projector_module
from factory.graph.projector import OPERATOR_REASON, GraphReplaced, Projector, apply
from factory.graph.queries import GraphQueries, GraphUnavailable
from factory.graph.schema import CONSTRAINTS
from factory.persistence.projection import LockedOutbox, Outbox, OutboxEntry
from factory.persistence.retention import prune_telemetry
from factory.persistence.store import PostgresRunStore
from factory.runtime.owner import CommittedStep, OwnerState, SimulationOwner
from support.databases import (
    NEO4J,
    Proxy,
    engine_for,
    graph_driver,
    in_loop,
    play,
    rows,
    scalar,
    until,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.xdist_group("neo4j"),
    pytest.mark.usefixtures("empty_graph"),
]

Dump = tuple[list[Any], list[Any]]


@asynccontextmanager
async def stack(
    config: FactoryConfig, database: str, uri: str = NEO4J
) -> AsyncIterator[tuple[AsyncEngine, AsyncDriver, Projector]]:
    async with engine_for(database) as engine, graph_driver(uri) as driver:
        yield engine, driver, Projector(driver, Outbox(engine), config)


async def read(driver: AsyncDriver, query: str, **parameters: Any) -> list[dict[str, Any]]:
    result = await driver.execute_query(query, parameters, database_="neo4j")  # type: ignore[arg-type]
    return [record.data() for record in result.records]


async def dump(driver: AsyncDriver) -> Dump:
    """Everything in the graph, without the marker, in a comparable form."""
    key = "labels(n)[0] + ':' + coalesce(n.run_id, '') + ':' + coalesce(n.asset_id, '') + ':' + "
    key += (
        "coalesce(n.event_id, n.alert_id, n.command_id, n.work_order_id, n.sensor_id, "
        "n.engineer_id, n.buffer_id, n.part_id, n.id, '') + ':' + "
        "CASE WHEN n:SensorReading OR n:MachineStateHistory THEN toString(n.sequence) ELSE '' END"
    )
    nodes = await read(
        driver,
        f"MATCH (n) WHERE NOT n:ProjectionMarker RETURN {key} AS key, properties(n) AS p",
    )
    other = key.replace("n.", "o.").replace("(n)", "(o)")
    edges = await read(
        driver,
        f"MATCH (n)-[r]->(o) RETURN {key} AS source, type(r) AS type, {other} AS target",
    )
    return (
        sorted(((n["key"], n["p"]) for n in nodes), key=lambda n: n[0]),
        sorted((e["source"], e["type"], e["target"]) for e in edges),
    )


async def project_all(projector: Projector) -> None:
    await projector.prepare()
    while await projector.project_batch():
        pass


async def count(driver: AsyncDriver, label: str) -> int:
    query = "MATCH (n) WHERE $label IN labels(n) RETURN count(n) AS n"
    return int((await read(driver, query, label=label))[0]["n"])


# --- Seed ---


@in_loop
async def test_the_seed_is_complete_and_idempotent(config: FactoryConfig, database: str) -> None:
    async with stack(config, database) as (_, driver, projector):
        await projector.prepare()
        first = await dump(driver)
        for _ in range(2):
            await Projector(driver, Outbox(projector._outbox._engine), config).prepare()
        assert await dump(driver) == first
        counts = {
            label: await count(driver, label)
            for label in ("Factory", "Area", "Machine", "Component", "Sensor", "Engineer")
        }
        assert counts == {
            "Factory": 1,
            "Area": len(config.layout.areas),
            "Machine": 10,
            "Component": 5 * 3 + 3 * 2 + 2 * 2,
            "Sensor": 20,
            "Engineer": 3,
        }
        assert await count(driver, "FailureMode") == 5
        # Every machine is somewhere, has components and sensors, and somebody responsible.
        lonely = await read(
            driver,
            """MATCH (m:Machine) WHERE NOT (m)-[:LOCATED_IN]->(:Area)-[:PART_OF]->(:Factory)
            OR NOT (m)-[:HAS_COMPONENT]->(:Component)
            OR (m.type <> 'ROBOT' AND NOT
                (m)-[:HAS_COMPONENT]->(:Component)-[:CAN_FAIL_WITH]->(:FailureMode))
            OR NOT (:Sensor)-[:MONITORS]->(m) OR NOT (:Engineer)-[:RESPONSIBLE_FOR]->(m)
            RETURN m.id AS id""",
        )
        assert lonely == []
        found = await read(driver, "SHOW CONSTRAINTS YIELD name RETURN name")
        wanted = {c.split()[2] for c in CONSTRAINTS if c.startswith("CREATE CONSTRAINT")}
        assert wanted <= {c["name"] for c in found}
        # What can fail is on the right component.
        cooling = await read(
            driver,
            """MATCH (c:Component)-[:CAN_FAIL_WITH]->(:FailureMode {id: 'COOLING_FAILURE'})
            RETURN DISTINCT c.type AS type""",
        )
        assert cooling == [{"type": "COOLING_SYSTEM"}]


# --- Projection ---


@in_loop
async def test_quiet_steps_advance_the_graph_clock_and_measurements(
    config: FactoryConfig, database: str
) -> None:
    async with stack(config, database) as (engine, driver, projector):
        run = await play(config, engine, "nominal_baseline", 1)
        await project_all(projector)
        old_count = await scalar(engine, "SELECT count(*) FROM graph_outbox")
        record = run.session.step()
        await run.store.commit_step(run.session.run, record, run.session.floor())
        assert await scalar(engine, "SELECT count(*) FROM graph_outbox") == old_count
        await project_all(projector)
        clock = await read(
            driver,
            "MATCH (r:SimulationRun) RETURN r.last_sequence AS sequence, "
            "r.simulated_time AS seconds",
        )
        assert clock == [
            {"sequence": record.frame.sequence, "seconds": record.frame.simulated_time}
        ]
        assert await count(driver, "SensorReading") == 2 * len(record.frame.readings)
        assert await count(driver, "MachineStateHistory") == 2 * len(record.frame.tags)
        metrics = await read(
            driver,
            "MATCH (m:MachineMetrics) RETURN m.asset_id AS asset, m.sequence AS sequence, "
            "m.power_w AS power",
        )
        assert {m["asset"]: (m["sequence"], m["power"]) for m in metrics} == {
            asset: (record.frame.sequence, tag.power_w) for asset, tag in record.frame.tags.items()
        }


@in_loop
async def test_projection_prunes_retained_history_and_rebuilds_expired_runs(
    config: FactoryConfig, database: str
) -> None:
    async with stack(config, database) as (engine, driver, projector):
        old = await play(config, engine, "cooling_failure", 150)
        await project_all(projector)
        await prune_telemetry(engine, keep_runs=1, keep_steps=12)
        await project_all(projector)
        assert await count(driver, "SensorReading") == await scalar(
            engine, "SELECT count(*) FROM readings"
        )
        assert await count(driver, "MachineStateHistory") == await scalar(
            engine, "SELECT count(*) FROM asset_states"
        )
        bounds = await read(
            driver,
            "MATCH (r:SimulationRun) RETURN r.readings_from_sequence AS first, "
            "r.last_sequence AS last",
        )
        assert bounds == [{"first": 139, "last": 150}]

        await play(config, engine, "nominal_baseline", 15)
        await prune_telemetry(engine, keep_runs=1, keep_steps=12)
        await project_all(projector)
        assert await count(driver, "SensorReading") == await scalar(
            engine, "SELECT count(*) FROM readings"
        )
        assert await count(driver, "MachineStateHistory") == await scalar(
            engine, "SELECT count(*) FROM asset_states"
        )
        assert await count(driver, "Event") == await scalar(engine, "SELECT count(*) FROM events")
        expired = await read(
            driver,
            "MATCH (r:SimulationRun {run_id:$run}) RETURN r.readings_from_sequence AS first, "
            "r.snapshot_sequence AS snapshot",
            run=old.run_id,
        )
        assert expired == [{"first": None, "snapshot": None}]
        metrics = await read(
            driver,
            "MATCH (m:MachineMetrics {run_id:$run}) RETURN m.asset_id AS asset, "
            "m.downtime_s AS downtime, m.power_w AS power",
            run=old.run_id,
        )
        assert len(metrics) == 10 and all(m["power"] is None for m in metrics)
        assert {m["asset"]: m["downtime"] for m in metrics} == {
            asset: tag.downtime_s for asset, tag in old.records[-1].frame.tags.items()
        }
        before = await dump(driver)
        await projector.rebuild()
        await project_all(projector)
        assert await dump(driver) == before


@in_loop
async def test_a_run_is_projected_completely(config: FactoryConfig, database: str) -> None:
    async with stack(config, database) as (engine, driver, projector):
        run = await play(config, engine, "cooling_failure", 600)
        await project_all(projector)
        # How far the graph is, which tells an older copy of it apart.
        mark = await read(driver, "MATCH (p:ProjectionMarker) RETURN p.last_outbox_id AS id")
        assert mark == [{"id": await scalar(engine, "SELECT max(outbox_id) FROM graph_outbox")}]
        at = {"run": run.run_id}
        last = run.records[-1]
        assert last.twin is not None
        states = await read(driver, "MATCH (s:MachineState {run_id: $run}) RETURN s", **at)
        assert {
            s["s"]["asset_id"]: (s["s"]["operating_state"], s["s"]["health"], s["s"]["derated"])
            for s in states
        } == {
            a: (str(t.operating_state), str(v.health), v.derated)
            for a, t in last.frame.tags.items()
            for v in [last.twin.assets[a]]
        }
        raised = await scalar(
            engine, "SELECT count(*) FROM events WHERE event_type = 'AlertRaised'"
        )
        assert await count(driver, "Alert") == raised >= 3
        active = await read(driver, "MATCH (a:Alert {active: true}) RETURN a.alert_id AS id")
        assert {a["id"] for a in active} == {a.alert_id for a in last.twin.alerts}
        decided = await scalar(
            engine, "SELECT count(*) FROM events WHERE event_type = 'ControlDecision'"
        )
        assert await count(driver, "ControlAction") == decided >= 5
        orders = await read(
            driver,
            """MATCH (w:WorkOrder {run_id: $run})-[:FOR_MACHINE]->(m:Machine)
            MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
            MATCH (w)-[:CONFIRMED_CAUSE]->(f:FailureMode)
            MATCH (w)-[:REPAIRS]->(c:Component)
            RETURN w.status AS status, m.id AS machine, e.id AS engineer, f.id AS cause,
                   c.id AS component, COUNT { (w)-[:ADDRESSES]->(:Alert) } AS alerts""",
            **at,
        )
        assert orders == [
            {
                "status": "COMPLETED",
                "machine": "CNC-01",
                "engineer": "ENG-AHMED",
                "cause": "COOLING_FAILURE",
                "component": "CNC-01-COOLING_SYSTEM",
                "alerts": raised,
            }
        ]
        # Episodes and state changes only: most states don't change in a step.
        changes = await rows(engine, "SELECT payload FROM graph_outbox")
        assert sum(len(p.get("machine_states", [])) for (p,) in changes) < 600 * 10 / 10
        total = await read(
            driver,
            "MATCH (n {run_id: $run}) WHERE n:SimulationRun OR n:MachineState "
            "OR n:Alert OR n:ControlAction OR n:WorkOrder RETURN count(n) AS n",
            **at,
        )
        assert total[0]["n"] < 60
        assert await count(driver, "SensorReading") == await scalar(
            engine, "SELECT count(*) FROM readings"
        )
        assert await count(driver, "MachineStateHistory") == await scalar(
            engine, "SELECT count(*) FROM asset_states"
        )
        assert await count(driver, "Event") == await scalar(engine, "SELECT count(*) FROM events")
        unscoped = await read(
            driver,
            """MATCH (n) WHERE (n:MachineState OR n:Alert OR n:ControlAction OR n:WorkOrder)
            AND NOT (n)-[:IN_RUN]->(:SimulationRun {run_id: n.run_id}) RETURN n""",
        )
        assert unscoped == []


@in_loop
async def test_projecting_again_changes_nothing(
    config: FactoryConfig, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with stack(config, database) as (engine, driver, projector):
        await play(config, engine, "cooling_failure", 480)
        await project_all(projector)
        first = await dump(driver)
        async with projector._outbox.exclusively() as outbox:
            entries = await outbox.replay_everything()
        assert entries > 20
        assert await dump(driver) == first
        # Also in other portions: every intermediate state has been passed before.
        monkeypatch.setattr(projector_module, "BATCH", 3)
        while await projector.project_batch():
            pass
        assert await dump(driver) == first


@in_loop
async def test_a_crash_between_the_graph_and_the_outbox_is_harmless(
    config: FactoryConfig, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with stack(config, database) as (engine, driver, projector):
        await play(config, engine, "cooling_failure", 480)
        await projector.prepare()

        async def crash(*_: object) -> None:
            raise ConnectionResetError("killed")

        with monkeypatch.context() as patch:
            patch.setattr(LockedOutbox, "mark_projected", crash)
            with pytest.raises(Exception, match="killed"):
                await projector.project_batch()
        assert await count(driver, "Alert") > 0  # the graph has it
        pending = "SELECT count(*) FROM graph_outbox WHERE projected_at IS NULL"
        everything = await scalar(engine, "SELECT count(*) FROM graph_outbox")
        assert await scalar(engine, pending) == everything  # the outbox doesn't know

        after_crash = Projector(driver, Outbox(engine), config)
        await project_all(after_crash)
        assert await scalar(engine, pending) == 0
        found = await dump(driver)
        await after_crash.rebuild()
        await project_all(after_crash)
        assert await dump(driver) == found


@in_loop
async def test_older_entries_never_overwrite_newer_state(
    config: FactoryConfig, database: str
) -> None:
    async with stack(config, database) as (engine, driver, projector):
        await play(config, engine, "cooling_failure", 600)
        await play(config, engine, "nominal_baseline", 1)  # which ends the first run
        await project_all(projector)
        first = await dump(driver)
        async with projector._outbox.exclusively() as outbox:
            await outbox.replay_everything()
            entries = await outbox.pending(1000)
        assert len(entries) > 20
        async with driver.session(database="neo4j") as session:
            for entry in reversed(entries):
                await session.execute_write(apply, [entry])
        assert await dump(driver) == first


@in_loop
async def test_a_work_order_has_one_engineer_at_a_time(
    config: FactoryConfig, database: str
) -> None:
    async with stack(config, database) as (engine, driver, projector):
        await play(config, engine, "cooling_failure", 320)
        await projector.prepare()
        async with projector._outbox.exclusively() as outbox:
            entries = await outbox.pending(1000)
        change = next(
            e
            for e in reversed(entries)
            if any(o["engineer_id"] for o in e.payload.get("work_orders", []))
        )
        (order,) = change.payload["work_orders"]

        def assigned(outbox_id: int, engineer_id: str | None) -> OutboxEntry:
            payload = {"work_orders": [{**order, "engineer_id": engineer_id}]}
            return dataclasses.replace(change, outbox_id=outbox_id, payload=payload)

        omar, nobody = assigned(10_001, "ENG-OMAR"), assigned(10_002, None)
        sara = assigned(10_003, "ENG-SARA")
        async with driver.session(database="neo4j") as session:
            for batch, expected in (
                (entries, ["ENG-AHMED"]),
                ([omar], ["ENG-OMAR"]),
                (entries, ["ENG-OMAR"]),  # old news
                ([nobody], []),
                ([omar, nobody, sara], ["ENG-SARA"]),
            ):
                await session.execute_write(apply, batch)
                found = await read(
                    driver, "MATCH (:WorkOrder)-[:ASSIGNED_TO]->(e:Engineer) RETURN e.id AS id"
                )
                assert [e["id"] for e in found] == expected


@in_loop
async def test_runs_never_mix(config: FactoryConfig, database: str) -> None:
    async with stack(config, database) as (engine, driver, projector):
        old = await play(config, engine, "cooling_failure", 330)
        new = await play(config, engine, "nominal_baseline", 20)
        async with projector._outbox.exclusively() as outbox:
            entries = await outbox.pending(1000)
        await projector.prepare()
        # The old run arrives late, after the new one.
        late = [e for e in entries if e.run_id == old.run_id]
        async with driver.session(database="neo4j") as session:
            await session.execute_write(apply, [e for e in entries if e.run_id == new.run_id])
            await session.execute_write(apply, late)
        queries = GraphQueries(driver)
        assert await queries.abnormal_sensors(new.run_id) == []
        assert await queries.why(new.run_id, "CNC-01") == []
        assert await queries.abnormal_sensors(old.run_id)
        runs = await read(driver, "MATCH (r:SimulationRun) RETURN r.run_id AS id, r.status AS s")
        assert {r["id"]: r["s"] for r in runs} == {
            old.run_id: "INTERRUPTED",
            new.run_id: "RUNNING",
        }
        nodes, _ = await queries.neighbourhood("CNC-01", new.run_id)
        assert {n.properties.get("run_id") for n in nodes} == {None, new.run_id}
        state = next(n for n in nodes if n.label == "MachineState")
        assert state.properties["health"] == "NORMAL"


@in_loop
async def test_an_operators_command_becomes_an_action_but_a_demo_fault_does_not(
    config: FactoryConfig, database: str
) -> None:
    published: list[CommittedStep] = []
    async with stack(config, database) as (engine, driver, projector):
        store = PostgresRunStore(engine, SnapshotBuilder(config))
        owner = SimulationOwner(config, store, published.append)
        task = asyncio.create_task(owner.run("nominal_baseline", paused=True))
        await until(lambda: owner.state is OwnerState.PAUSED)
        fault = config.scenarios["cooling_failure"].faults[0]
        owner.submit(StopAsset("operator-1", "CNC-02"))
        owner.submit(SetSpeed("refused-1", "CNC-03", 1.9))
        owner.submit_fault("demo-1", fault)
        owner.single_step()
        await until(lambda: len(published) == 2)
        owner.stop()
        await task
        await project_all(projector)
        actions = await read(
            driver,
            """MATCH (c:ControlAction)-[:TARGETS]->(m:Machine)
            RETURN c.command_id AS id, c.origin AS origin, c.action AS action, m.id AS machine,
                   c.reason AS reason""",
        )
        assert actions == [
            {
                "id": "operator-1",
                "origin": "OPERATOR",
                "action": "StopAsset",
                "machine": "CNC-02",
                "reason": OPERATOR_REASON,  # not a text that reads like a motive
            }
        ]
        everything = str(await dump(driver))
        assert "demo-1" not in everything and "InjectFault" not in everything
        statuses = {c.command_id: str(c.status) for c in published[-1].record.commands}
        assert statuses["refused-1"] == "REJECTED"


@in_loop
async def test_a_refused_twin_action_and_a_same_step_clear_reach_the_graph(
    config: FactoryConfig, database: str
) -> None:
    """Neither happens in today's scenarios, so their entries are made here: the plant
    refusing the twin's first command, and an alert raised and cleared in one step."""
    async with stack(config, database) as (engine, driver, projector):
        await play(config, engine, "cooling_failure", 150)  # the first decision is at step 144
        await project_all(projector)
        [action] = await read(
            driver,
            "MATCH (c:ControlAction) RETURN c.run_id AS run, c.command_id AS id, "
            "c.rejected AS rejected ORDER BY id LIMIT 1",
        )
        assert action["rejected"] is False
        at = {"sequence": 151, "simulated_time": 151.0}
        raised = {
            "alert_id": "AL-9001", "episode_id": "EP-9001", "asset_id": "CNC-02",
            "kind": "LIMIT", "severity": "WARNING", "basis": "OBSERVED", "message": "made up",
            "value": 1.0, "threshold": 0.5, "unit": "C", "expected": None, "sensor_ids": [],
            "suspected_cause": None, **at,
        }  # fmt: skip
        entry = OutboxEntry(
            10**9,
            action["run"],
            151,
            {
                "control_rejected": [{"command_id": action["id"], "rejection": "locked", **at}],
                "alerts_raised": [raised],
                "alerts_cleared": [{"alert_id": "AL-9001", "reason": "made up", **at}],
            },
        )
        older = dataclasses.replace(entry, outbox_id=1, payload={"control_actions": []})
        async with driver.session(database="neo4j") as session:
            for _ in range(2):  # applying an entry again changes nothing
                await session.execute_write(apply, [entry])
            await session.execute_write(apply, [older])
        [refused] = await read(
            driver,
            "MATCH (c:ControlAction {command_id: $id}) "
            "RETURN c.rejected AS rejected, c.rejection AS rejection",
            id=action["id"],
        )
        assert refused == {"rejected": True, "rejection": "locked"}
        [alert] = await read(
            driver,
            "MATCH (a:Alert {alert_id: 'AL-9001'}) RETURN a.active AS active, "
            "a.cleared_at AS cleared_at, a.clear_reason AS reason",
        )
        assert alert == {"active": False, "cleared_at": 151.0, "reason": "made up"}


# --- Rebuild ---


@in_loop
async def test_the_graph_can_be_rebuilt(config: FactoryConfig, database: str) -> None:
    async with stack(config, database) as (engine, driver, projector):
        await play(config, engine, "cooling_failure", 480)
        await play(config, engine, "conveyor_jam", 100)
        await project_all(projector)
        good = await dump(driver)
        await read(driver, "MATCH (a:Alert) SET a.active = true, a.message = 'damaged'")
        await read(driver, "MATCH (w:WorkOrder) DETACH DELETE w")
        await read(driver, "CREATE (:Machine {id: 'CNC-99'})")
        assert await dump(driver) != good
        total = await scalar(engine, "SELECT count(*) FROM graph_outbox")
        assert await projector.rebuild() == total
        while await projector.project_batch():
            pass
        assert await dump(driver) == good


@in_loop
@pytest.mark.parametrize(
    "damage", ["emptied", "older backup", "old projection schema", "other database", "other config"]
)
async def test_a_graph_that_does_not_belong_to_the_database_is_rebuilt(
    config: FactoryConfig, database: str, damage: str
) -> None:
    async with stack(config, database) as (engine, driver, projector):
        await play(config, engine, "cooling_failure", 330)
        await project_all(projector)
        good = await dump(driver)
        if damage == "emptied":
            await clear_graph(driver)
        elif damage == "older backup":
            await read(driver, "MATCH (p:ProjectionMarker) SET p.last_outbox_id = 3")
            await read(driver, "MATCH (a:Alert) DETACH DELETE a")
        elif damage == "old projection schema":
            await read(driver, "MATCH (p:ProjectionMarker) REMOVE p.schema_version")
            await read(driver, "MATCH (v:SensorReading) WITH v LIMIT 1 DETACH DELETE v")
        elif damage == "other database":
            await read(driver, "MATCH (p:ProjectionMarker) SET p.store_id = 'another'")
            await read(driver, "CREATE (:Alert {run_id: 'x', alert_id: 'y', active: true})")
        else:
            await read(driver, "MATCH (f:Factory) SET f.config_version = 'old'")
            await read(driver, "CREATE (:Machine {id: 'CNC-99'})")
        await project_all(Projector(driver, Outbox(engine), config))
        assert await dump(driver) == good


@in_loop
async def test_an_interrupted_rebuild_is_finished_later(
    config: FactoryConfig, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with stack(config, database) as (engine, driver, projector):
        await play(config, engine, "cooling_failure", 330)
        await project_all(projector)
        good = await dump(driver)

        async def crash(*_: object) -> None:
            raise ConnectionResetError("killed")

        with monkeypatch.context() as patch:
            patch.setattr(projector_module, "seed", crash)
            with pytest.raises(Exception, match="killed"):
                await projector.rebuild()
        assert await count(driver, "Machine") == 0
        await project_all(Projector(driver, Outbox(engine), config))
        assert await dump(driver) == good


def once(real: Any, first: Any) -> Any:
    """`first` instead of `real`, but only for the first call."""
    calls = iter([first])

    async def function(*arguments: Any) -> Any:
        return await next(calls, real)(*arguments)

    return function


async def killed(*_: object) -> None:
    raise ConnectionResetError("killed")


def interrupt_rebuild(patch: pytest.MonkeyPatch, when: str) -> None:
    if when == "before the seed":
        patch.setattr(projector_module, "seed", once(projector_module.seed, killed))
    else:
        real = LockedOutbox.replay_everything
        patch.setattr(LockedOutbox, "replay_everything", once(real, killed))


@in_loop
@pytest.mark.parametrize("when", ["before the seed", "after the seed"])
async def test_a_running_projector_repairs_an_interrupted_rebuild(
    config: FactoryConfig, database: str, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    async with stack(config, database) as (engine, driver, projector):
        await play(config, engine, "cooling_failure", 330)
        projection = asyncio.create_task(projector.run())
        await until(lambda: projector.status.available and projector.status.lag_steps == 0)
        good = await dump(driver)
        interrupt_rebuild(monkeypatch, when)
        with pytest.raises(Exception, match="killed"):
            await Projector(driver, Outbox(engine), config).rebuild()  # in another process
        assert await dump(driver) != good

        async def refilled() -> bool:
            marked = await count(driver, "ProjectionMarker") == 1
            return marked and await scalar(engine, pending) == 0

        pending = "SELECT count(*) FROM graph_outbox WHERE projected_at IS NULL"
        await until(refilled, timeout=40)
        assert await dump(driver) == good
        projection.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await projection


@in_loop
async def test_new_entries_never_cover_up_an_interrupted_rebuild(
    config: FactoryConfig, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with stack(config, database) as (engine, driver, projector):
        run = await play(config, engine, "cooling_failure", 300)
        await project_all(projector)
        interrupt_rebuild(monkeypatch, "after the seed")
        with pytest.raises(Exception, match="killed"):
            await projector.rebuild()
        for _ in range(30):  # the trip
            session = run.session
            await run.store.commit_step(session.run, session.step(), session.floor())
        with pytest.raises(GraphReplaced):
            await projector.project_batch()
        assert await count(driver, "ProjectionMarker") == 0


@in_loop
@pytest.mark.parametrize("who", ["this process", "another process", "the projector itself"])
async def test_a_graph_that_is_being_rebuilt_says_so(
    config: FactoryConfig, database: str, monkeypatch: pytest.MonkeyPatch, who: str
) -> None:
    async with stack(config, database) as (engine, driver, projector):
        await play(config, engine, "cooling_failure", 330)
        projection = asyncio.create_task(projector.run())
        await until(lambda: projector.status.available and projector.status.lag_steps == 0)
        queries, projected = GraphQueries(driver), projector.last_projected
        await queries.check(projected)
        with pytest.raises(GraphUnavailable):
            await queries.check(projected + 1)
        reached, go_on = asyncio.Event(), asyncio.Event()
        real = projector_module.seed

        async def slow(*arguments: Any) -> None:
            reached.set()
            await go_on.wait()
            await real(*arguments)

        monkeypatch.setattr(projector_module, "seed", once(real, slow))
        rebuild = None
        if who == "the projector itself":
            await read(driver, "MATCH (p:ProjectionMarker) DELETE p")
        else:
            another = Projector(driver, Outbox(engine), config)
            rebuild = asyncio.create_task(
                (projector if who == "this process" else another).rebuild()
            )
        await reached.wait()
        with pytest.raises(GraphUnavailable):
            await queries.check(projected)
        await until(lambda: not projector.status.available, timeout=5)
        await asyncio.sleep(1.5)  # and it stays that way
        status = projector.status
        assert (status.available, status.error) == (False, projector_module.REBUILDING)
        assert (status.projected_sequence, status.lag_steps) == (None, None)
        go_on.set()
        if rebuild is not None:
            await rebuild
        await until(lambda: projector.status.available and projector.status.pending_changes == 0)
        assert projector.status.lag_steps == 0
        await queries.check(projected)
        projection.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await projection


# --- Lag and outages ---


@in_loop
async def test_the_lag_is_shown(config: FactoryConfig, database: str) -> None:
    async with stack(config, database) as (engine, _, projector):
        run = await play(config, engine, "cooling_failure", 150)
        await projector.prepare()
        await projector._update_status(None)
        behind = projector.status
        assert (behind.run_id, behind.projected_sequence) == (run.run_id, None)
        assert behind.pending_changes > 5
        while await projector.project_batch():
            pass
        await projector._update_status(None)
        current = projector.status
        assert current.available and current.error is None
        assert (current.projected_sequence, current.lag_steps) == (150, 0)
        assert (current.pending_changes, current.lag_wall_s) == (0, 0.0)

        session = run.session
        for _ in range(200):  # the warning and the derating come at 144 s, the trip at 310 s
            await run.store.commit_step(session.run, session.step(), session.floor())
        await projector._update_status(None)
        lagging = projector.status
        first = await scalar(
            engine, "SELECT min(sequence) FROM graph_outbox WHERE projected_at IS NULL"
        )
        assert first > 150
        # Quiet steps now carry readings and metrics, so the clock may advance only when the
        # projector has actually copied them.
        assert (lagging.projected_sequence, lagging.lag_steps) == (150, 200)
        assert lagging.lag_wall_s > 0


@in_loop
async def test_a_graph_outage_never_stops_the_simulation(
    config: FactoryConfig, database: str
) -> None:
    target = urlsplit(NEO4J)
    assert target.hostname is not None and target.port is not None
    published: list[CommittedStep] = []
    async with (
        Proxy(target.hostname, target.port) as proxy,
        stack(config, database, f"bolt://127.0.0.1:{proxy.port}") as (engine, driver, projector),
    ):

        def on_commit(step: CommittedStep) -> None:
            published.append(step)
            projector.notify()

        store = PostgresRunStore(engine, SnapshotBuilder(config))
        owner = SimulationOwner(config, store, on_commit)
        simulation = asyncio.create_task(owner.run("cooling_failure"))
        await until(lambda: published)
        owner.set_pace(10.0)
        projection = asyncio.create_task(projector.run())
        await until(lambda: projector.status.available and projector.status.lag_steps == 0)
        proxy.cut()
        before = len(published)
        owner.submit(StopAsset("during-outage", "CNC-02"))
        await until(lambda: not projector.status.available)
        await until(lambda: projector.status.pending_changes > 0)
        assert projector.status.error
        await until(lambda: len(published) >= before + 20)
        assert owner.state is OwnerState.RUNNING
        assert owner.dropped_wall_s == 0
        with pytest.raises(GraphUnavailable):
            await GraphQueries(driver).downstream("CONV-01")
        proxy.restore()
        await until(lambda: projector.status.available and projector.status.pending_changes == 0)
        owner.stop()
        await simulation
        projection.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await projection
        async with graph_driver() as direct:
            actions = await read(direct, "MATCH (c:ControlAction) RETURN c.command_id AS id")
            assert {"id": "during-outage"} in actions


@in_loop
async def test_an_outage_is_noticed_while_nothing_needs_projecting(
    config: FactoryConfig, database: str
) -> None:
    target = urlsplit(NEO4J)
    assert target.hostname is not None and target.port is not None
    async with (
        Proxy(target.hostname, target.port) as proxy,
        stack(config, database, f"bolt://127.0.0.1:{proxy.port}") as (engine, _, projector),
    ):
        await play(config, engine, "nominal_baseline", 1)
        projection = asyncio.create_task(projector.run())
        await until(lambda: projector.status.available and projector.status.pending_changes == 0)
        proxy.cut()
        await until(lambda: not projector.status.available, timeout=5)
        assert projector.status.error and projector.status.pending_changes == 0
        proxy.restore()
        await until(lambda: projector.status.available)
        projection.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await projection


@in_loop
async def test_without_postgresql_the_graph_does_not_claim_to_be_current(
    config: FactoryConfig, database: str
) -> None:
    url = make_url(database)
    assert url.host is not None and url.port is not None
    async with Proxy(url.host, url.port) as proxy:
        through = url.set(port=proxy.port).render_as_string(hide_password=False)
        async with stack(config, through) as (_, _, projector):
            projection = asyncio.create_task(projector.run())
            await until(lambda: projector.status.available)
            proxy.cut()
            await until(lambda: not projector.status.available, timeout=10)
            assert projector.status.error
            proxy.restore()
            await until(lambda: projector.status.available)
            projection.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await projection


# --- Queries ---


@in_loop
async def test_the_reference_queries(config: FactoryConfig, database: str) -> None:
    async with stack(config, database) as (engine, driver, projector):
        run = await play(config, engine, "cooling_failure", 330)  # tripped, engineer on the way
        await project_all(projector)
        queries = GraphQueries(driver)

        sensors = await queries.abnormal_sensors(run.run_id)
        assert {(s["sensor_id"], s["asset_id"], s["engineer_id"]) for s in sensors} == {
            ("CNC-01-TEMP", "CNC-01", "ENG-AHMED")
        }
        area = next(a.name for a in config.layout.areas if a.id == config.asset("CNC-01").area)
        assert {(s["area"], s["engineer"]) for s in sensors} == {(area, "Ahmed")}

        stop = (await queries.why(run.run_id, "CNC-01", "StopAsset"))[0]
        alert = next(a for a in run.records[-1].twin.alerts if a.severity == "CRITICAL")  # type: ignore[union-attr]
        assert stop["alert_id"] == alert.alert_id
        assert (stop["severity"], stop["basis"]) == ("CRITICAL", "OBSERVED")
        assert stop["measured"] == alert.value >= stop["threshold"]
        assert stop["sensor_ids"] == ["CNC-01-TEMP"]
        assert stop["suspected_causes"] == [str(alert.suspected)]
        assert len(stop["work_order_ids"]) == 1
        assert stop["confirmed_causes"] == []  # nobody has looked yet
        everything = await queries.why(run.run_id, "CNC-01")
        assert [r["decided_at_s"] for r in everything] == sorted(
            (r["decided_at_s"] for r in everything), reverse=True
        )
        assert {r["action"] for r in everything} >= {"StopAsset", "SetSpeed", "SetCoolantBoost"}

        downstream = await queries.downstream("CONV-01")
        assert [(d["asset_id"], d["distance"]) for d in downstream] == [
            ("ROBOT-01", 1),
            ("ROBOT-02", 1),
            ("ROBOT-03", 1),
            ("CONV-02", 2),
        ]

        session = run.session
        for _ in range(60):
            await run.store.commit_step(session.run, session.step(), session.floor())
        await project_all(projector)
        stop = (await queries.why(run.run_id, "CNC-01", "StopAsset"))[0]
        assert stop["confirmed_causes"] == ["COOLING_FAILURE"]


@in_loop
async def test_the_neighbourhood_of_an_asset(config: FactoryConfig, database: str) -> None:
    async with stack(config, database) as (engine, driver, projector):
        run = await play(config, engine, "cooling_failure", 330)
        await project_all(projector)
        queries = GraphQueries(driver)
        nodes, edges = await queries.neighbourhood("CNC-01", run.run_id)
        ids = {n.node_id for n in nodes}
        assert len(ids) == len(nodes) < 40
        assert len({(e.source, e.type, e.target) for e in edges}) == len(edges)
        assert all(e.source in ids and e.target in ids for e in edges)
        assert {
            "Machine:CNC-01",
            "Machine:CONV-01",
            "Sensor:CNC-01-TEMP",
            "Engineer:ENG-AHMED",
            "Component:CNC-01-COOLING_SYSTEM",
            "FailureMode:COOLING_FAILURE",
            "MachineState:CNC-01",
        } <= ids
        labels = {n.label for n in nodes}
        assert {"Area", "Factory", "Alert", "WorkOrder", "ControlAction"} <= labels
        types = {e.type for e in edges}
        assert {"TRIGGERED_BY", "RAISED_BY", "SUSPECTED_CAUSE", "ASSIGNED_TO", "FEEDS"} <= types
        assert "Machine:CNC-02" not in ids
        topology, _ = await queries.neighbourhood("CNC-01", None)
        assert not {n.label for n in topology} & {"Alert", "WorkOrder", "MachineState"}


@in_loop
async def test_queries_need_a_graph() -> None:
    async with graph_driver() as driver:
        with pytest.raises(GraphUnavailable):  # not "there is no such machine"
            await GraphQueries(driver).neighbourhood("CNC-01", None)
