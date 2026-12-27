"""The graph that generated queries read agrees with PostgreSQL and the configuration.

A generated query can only be as accurate as the graph. So, on the frozen fixture, every label
and property that GRAPH_SCHEMA describes to the model is compared with what the tables, the
events and the YAML files in config/ say. The expected values are derived here from the stored
rows, never by running the projector's own code again.
"""

import asyncio
import uuid
from collections import Counter, defaultdict
from collections.abc import AsyncIterator, Collection, Iterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from neo4j import AsyncDriver
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

import ai_fixture
from cypher_accuracy import compare
from factory.ai.cypher import ENDPOINTS, run_generated, validate
from factory.ai.llm import (
    ALL_DONE,
    BACK_AT_FULL_SPEED,
    PAST_PROBLEMS,
    PAST_PROBLEMS_OF_ONE,
    SEPARATE_PERIODS,
    SLOWED_PERIOD,
    YES_OR_NO,
)
from factory.domain.config import FactoryConfig
from factory.domain.enums import COMPONENTS, AckStatus, AssetType
from factory.domain.events import CommandRejected, ControlDecision, FactoryEvent
from factory.graph.projector import OPERATOR_REASON
from factory.graph.schema import RUN_LABELS
from factory.persistence.outbox import machine_keys, step_payload
from factory.runtime.session import SimulationSession
from support.databases import POSTGRES, database_url, engine_for, execute, graph_driver, in_loop
from test_ai_prompt import described_properties

pytestmark = [pytest.mark.integration, pytest.mark.xdist_group("neo4j")]
QUESTIONS = Path(__file__).parents[2] / "eval" / "ai_questions.yaml"

CONFIG = Path(__file__).parents[1] / "config"
RUN_SCOPED = tuple(label for label in RUN_LABELS if label != "SimulationRun")
ASSET_COMMANDS = {"SetSpeed", "SetCoolantBoost", "StopAsset", "StartAsset"}
COMMAND_VALUE = {"SetSpeed": "speed_ratio", "SetCoolantBoost": "boost"}  # the one parameter

Row = dict[str, Any]


@pytest.fixture(scope="module")
def stored(config: FactoryConfig, migrated_template: str) -> Iterator[tuple[str, dict[str, str]]]:
    """The fixture's database URL and checkpoint → run ID. Built once for the module."""
    name = f"truth_{uuid.uuid4().hex}"
    url = database_url(name)

    async def build() -> dict[str, str]:
        await execute(POSTGRES, f"CREATE DATABASE {name} TEMPLATE {migrated_template}")
        async with engine_for(url) as engine, graph_driver() as driver:
            await ai_fixture.clear_graph(driver)
            return await ai_fixture.build(config, engine, driver)

    runs = asyncio.run(build())
    yield url, runs
    asyncio.run(execute(POSTGRES, f"DROP DATABASE {name} WITH (FORCE)"))


@asynccontextmanager
async def opened(url: str) -> AsyncIterator[tuple[AsyncEngine, AsyncDriver]]:
    async with engine_for(url) as engine, graph_driver() as driver:
        yield engine, driver


async def table(engine: AsyncEngine, query: str, **parameters: Any) -> list[Row]:
    async with engine.connect() as connection:
        result = await connection.execute(text(query), parameters)
        return [dict(row._mapping) for row in result.all()]


async def graph(driver: AsyncDriver, query: str, **parameters: Any) -> list[Row]:
    records, _, _ = await driver.execute_query(query, parameters, database_="neo4j")
    return [record.data() for record in records]


def plain(properties: Row) -> Row:
    """A node's properties without the projector's bookkeeping."""
    return {k: v for k, v in properties.items() if k != "version"}


def present(values: Row) -> Row:
    """Neo4j doesn't store null: a property that is None is simply missing."""
    return {k: v for k, v in values.items() if v is not None}


def assert_same(graph_side: dict[Any, Any], truth: dict[Any, Any], what: str) -> None:
    """Keys first, so that a missing or extra node is named before any value."""
    assert set(graph_side) == set(truth), (
        f"{what}: only in the graph {sorted(set(graph_side) - set(truth))}, "
        f"only in PostgreSQL {sorted(set(truth) - set(graph_side))}"
    )
    for key in sorted(truth):
        assert graph_side[key] == truth[key], f"{what} {key}"


def described(label: str) -> set[str]:
    return described_properties()[label]


def check_described(label: str, properties: Row, optional: Collection[str] = ()) -> None:
    """Only the properties the model is told about, and each one of them unless it is null."""
    names = set(plain(properties))
    assert names <= described(label), f"{label}: undescribed {sorted(names - described(label))}"
    missing = described(label) - names - set(optional)
    assert not missing, f"{label}: described but missing {sorted(missing)}"


def load(name: str) -> Any:
    return yaml.safe_load((CONFIG / name).read_text(encoding="utf-8"))


# --- Expected values from PostgreSQL ------------------------------------------------------------


async def raised_alerts(engine: AsyncEngine) -> list[Row]:
    return await table(
        engine,
        "SELECT run_id::text AS run_id, sequence, simulated_time, payload->'alert' AS alert "
        "FROM events WHERE event_type = 'AlertRaised' ORDER BY run_id, sequence, index",
    )


async def expected_alerts(engine: AsyncEngine) -> dict[tuple[str, str], Row]:
    clears: dict[tuple[str, str], Row] = {}
    for row in await table(
        engine,
        "SELECT run_id::text AS run_id, simulated_time, payload->>'alert_id' AS alert_id, "
        "payload->>'reason' AS reason FROM events WHERE event_type = 'AlertCleared' "
        "ORDER BY run_id, sequence, index",
    ):
        key = (row["run_id"], row["alert_id"])
        assert key not in clears, f"{key} cleared twice"
        clears[key] = row
    expected = {}
    for row in await raised_alerts(engine):
        a, run_id = row["alert"], row["run_id"]
        cleared = clears.get((run_id, a["alert_id"]))
        assert a["raised_at"] == row["simulated_time"]
        properties = {
            "run_id": run_id,
            "alert_id": a["alert_id"],
            "asset_id": a["asset_id"],
            "kind": a["kind"],
            "severity": a["severity"],
            "basis": a["basis"],
            "message": a["message"],
            "value": a["value"],
            "expected": a["expected"],
            "threshold": a["threshold"],
            "unit": a["unit"],
            "active": cleared is None,
            "cleared_at": cleared and cleared["simulated_time"],
            "clear_reason": cleared and cleared["reason"],
            "episode_id": a["episode_id"],
            "sequence": row["sequence"],
            "simulated_time": row["simulated_time"],
        }
        expected[(run_id, a["alert_id"])] = {
            "properties": present(properties),
            "affects": [a["asset_id"]],
            "raised_by": sorted(a["sensor_ids"]),
            "suspected": [a["suspected"]] if a["suspected"] else [],
            "runs": [run_id],
        }
    return expected


# --- Simulation runs ----------------------------------------------------------------------------


@in_loop
async def test_simulation_runs_are_the_stored_runs(stored: tuple[str, dict[str, str]]) -> None:
    url, runs = stored
    async with opened(url) as (engine, driver):
        truth = await table(
            engine,
            "SELECT r.run_id::text AS run_id, scenario_id, seed, status, started_at, ended_at, "
            "last_sequence, simulated_time, config_version, "
            "(SELECT min(sequence) FROM readings WHERE run_id=r.run_id) AS readings_from_sequence, "
            "(SELECT min(simulated_time) FROM readings WHERE run_id=r.run_id) AS readings_from_s, "
            "(SELECT min(sequence) FROM asset_states WHERE run_id=r.run_id) "
            "AS states_from_sequence, "
            "(SELECT min(simulated_time) FROM asset_states WHERE run_id=r.run_id) "
            "AS states_from_s, "
            "(SELECT max(sequence) FROM snapshots WHERE run_id=r.run_id) AS snapshot_sequence "
            "FROM runs r",
        )
        nodes = await graph(driver, "MATCH (r:SimulationRun) RETURN properties(r) AS p")
        factory = await graph(driver, "MATCH (f:Factory) RETURN f.config_version AS version")
    assert {r["run_id"] for r in truth} == set(runs.values())
    assert factory == [{"version": v} for v in {r.pop("config_version") for r in truth}]
    for node in nodes:
        check_described("SimulationRun", node["p"])
    found = {
        p["run_id"]: {
            "scenario_id": p["scenario_id"],
            "seed": p["seed"],
            "status": p["status"],
            "started_at": datetime.fromisoformat(p["started_at_utc"]),
            "ended_at": datetime.fromisoformat(p["ended_at_utc"]),
            "last_sequence": p["last_sequence"],
            "simulated_time": p["simulated_time"],
            "readings_from_sequence": p["readings_from_sequence"],
            "readings_from_s": p["readings_from_s"],
            "states_from_sequence": p["states_from_sequence"],
            "states_from_s": p["states_from_s"],
            "snapshot_sequence": p["snapshot_sequence"],
        }
        for p in (n["p"] for n in nodes)
    }
    expected = {r.pop("run_id"): r for r in truth}
    assert len(nodes) == len(found)
    assert_same(found, expected, "SimulationRun")


# --- Alerts -------------------------------------------------------------------------------------


@in_loop
async def test_retained_readings_and_machine_history_match_postgresql(
    stored: tuple[str, dict[str, str]],
) -> None:
    url, _ = stored
    async with opened(url) as (engine, driver):
        for label, relation, subject, table_name, key in (
            ("SensorReading", "READING_OF", "Sensor", "readings", "sensor_id"),
            ("MachineStateHistory", "STATE_OF", "Machine", "asset_states", "asset_id"),
        ):
            expected = await table(engine, f"SELECT * FROM {table_name}")
            for row in expected:
                row["run_id"] = str(row["run_id"])
            nodes = await graph(
                driver,
                f"MATCH (n:{label})-[:{relation}]->(s:{subject}) "
                "RETURN properties(n) AS p, s.id AS subject",
            )
            assert all(row["subject"] == row["p"][key] for row in nodes)

            def identity(row: Row, field: str = key) -> tuple[str, str, int]:
                return row["run_id"], row[field], row["sequence"]

            actual = {identity(row["p"]): row["p"] for row in nodes}
            truth = {identity(row): present(row) for row in expected}
            assert len(actual) == len(nodes)
            assert_same(actual, truth, label)
        latest = await table(
            engine,
            "SELECT DISTINCT ON (run_id, asset_id) * FROM asset_states "
            "ORDER BY run_id, asset_id, sequence DESC",
        )
        for row in latest:
            row["run_id"] = str(row["run_id"])
        metrics = await graph(driver, "MATCH (n:MachineMetrics) RETURN properties(n) AS p")
    assert_same(
        {(n["p"]["run_id"], n["p"]["asset_id"]): n["p"] for n in metrics},
        {(r["run_id"], r["asset_id"]): present(r) for r in latest},
        "latest machine metrics",
    )


@in_loop
async def test_extended_events_and_snapshot_facts_match_postgresql(
    stored: tuple[str, dict[str, str]],
) -> None:
    url, _ = stored
    async with opened(url) as (engine, driver):
        events = await table(engine, "SELECT * FROM events")
        for event in events:
            event["run_id"], event["event_id"] = str(event["run_id"]), str(event["event_id"])
        nodes = await graph(driver, "MATCH (e:Event) RETURN properties(e) AS p")
        actual = {n["p"]["event_id"]: n["p"] for n in nodes}
        assert len(actual) == len(nodes) == len(events)
        for event in events:
            p = actual[event["event_id"]]
            for name in (
                "run_id",
                "asset_id",
                "event_type",
                "sequence",
                "simulated_time",
                "correlation_id",
                "summary",
            ):
                assert p.get(name) == event[name]
            assert p["event_index"] == event["index"]
            if event["event_type"] == "RuleEvaluated":
                for key in ("rule_id", "triggered", "value", "threshold", "held_s"):
                    assert p.get(key) == event["payload"][key]
            if event["event_type"] == "WorkOrderChanged":
                order = event["payload"]["work_order"]
                assert p["work_order_id"] == order["work_order_id"]
                assert p["work_order_status"] == order["status"]
            check_described(
                "Event",
                p,
                described("Event")
                - {
                    "run_id",
                    "event_id",
                    "asset_id",
                    "event_type",
                    "sequence",
                    "event_index",
                    "simulated_time",
                    "recorded_at_utc",
                    "summary",
                },
            )
        runs = await table(
            engine,
            "SELECT run_id::text AS run_id, last_sequence, simulated_time, summary FROM runs",
        )
        production = await graph(driver, "MATCH (p:ProductionState) RETURN properties(p) AS p")
        assert_same(
            {n["p"]["run_id"]: n["p"] for n in production},
            {
                r["run_id"]: {
                    "run_id": r["run_id"],
                    "sequence": r["last_sequence"],
                    "simulated_time": r["simulated_time"],
                    **r["summary"]["production"],
                }
                for r in runs
            },
            "production",
        )
        snapshots = await table(
            engine,
            "SELECT DISTINCT ON (run_id) run_id::text AS run_id, sequence, "
            "simulated_time, snapshot "
            "FROM snapshots ORDER BY run_id, sequence DESC",
        )
        for label, section, key in (
            ("EngineerState", "engineers", "engineer_id"),
            ("BufferState", "buffers", "buffer_id"),
            ("Workpiece", "workpieces", "part_id"),
        ):
            nodes = await graph(driver, f"MATCH (n:{label}) RETURN properties(n) AS p")
            expected = {
                (s["run_id"], row[key]): present(
                    {
                        **row,
                        "run_id": s["run_id"],
                        "sequence": s["sequence"],
                        "simulated_time": s["simulated_time"],
                    }
                )
                for s in snapshots
                for row in s["snapshot"][section]
            }
            assert_same({(n["p"]["run_id"], n["p"][key]): n["p"] for n in nodes}, expected, label)


@in_loop
async def test_alerts_agree_with_the_raised_and_cleared_events(
    stored: tuple[str, dict[str, str]],
) -> None:
    url, runs = stored
    async with opened(url) as (engine, driver):
        expected = await expected_alerts(engine)
        nodes = await graph(
            driver,
            "MATCH (a:Alert) RETURN properties(a) AS p, "
            "[(a)-[:AFFECTS]->(m:Machine) | m.id] AS affects, "
            "[(a)-[:RAISED_BY]->(s:Sensor) | s.id] AS raised_by, "
            "[(a)-[:SUSPECTED_CAUSE]->(f:FailureMode) | f.id] AS suspected, "
            "[(a)-[:IN_RUN]->(r:SimulationRun) | r.run_id] AS runs",
        )
    assert expected, "the fixture has alerts"
    per_run = Counter(run for run, _ in expected)
    assert per_run == Counter(n["p"]["run_id"] for n in nodes), "alerts per run"
    assert {run for run, _ in expected} <= set(runs.values())
    for node in nodes:
        check_described("Alert", node["p"], optional={"cleared_at", "clear_reason", "expected"})
    found = {
        (n["p"]["run_id"], n["p"]["alert_id"]): {
            "properties": plain(n["p"]),
            "affects": n["affects"],
            "raised_by": sorted(n["raised_by"]),
            "suspected": n["suspected"],
            "runs": n["runs"],
        }
        for n in nodes
    }
    assert len(found) == len(nodes), "an alert is in the graph twice"
    assert_same(found, expected, "Alert")
    # The fixture covers both sides of every property that a question may filter on.
    assert {e["properties"]["active"] for e in expected.values()} == {True, False}
    assert any(e["suspected"] for e in expected.values())


@in_loop
async def test_the_active_alerts_are_those_of_the_last_snapshot(
    stored: tuple[str, dict[str, str]],
) -> None:
    """A second source: the snapshot of the last stored step lists the alerts still active."""
    url, _ = stored
    async with opened(url) as (engine, driver):
        last = await table(
            engine,
            "SELECT DISTINCT ON (s.run_id) s.run_id::text AS run_id, s.sequence, "
            "s.snapshot->'alerts' AS alerts FROM snapshots s "
            "ORDER BY s.run_id, s.sequence DESC",
        )
        latest = await table(
            engine,
            "SELECT run_id::text AS run_id, max(sequence) AS sequence FROM events "
            "WHERE event_type IN ('AlertRaised', 'AlertCleared') GROUP BY run_id",
        )
        active = await graph(
            driver,
            "MATCH (a:Alert {active: true}) RETURN a.run_id AS run_id, a.alert_id AS alert_id",
        )
    changed = {r["run_id"]: r["sequence"] for r in latest}
    found = {(a["run_id"], a["alert_id"]) for a in active}
    checked = 0
    for snapshot in last:
        if snapshot["sequence"] < changed.get(snapshot["run_id"], 0):
            continue  # this snapshot is older than the latest alert change: it can't tell
        checked += 1
        listed = {(snapshot["run_id"], a["alert_id"]) for a in snapshot["alerts"]}
        assert {k for k in found if k[0] == snapshot["run_id"]} == listed, snapshot["run_id"]
    assert checked >= 5


# --- Work orders --------------------------------------------------------------------------------


@in_loop
async def test_work_orders_agree_with_their_table_and_events(
    stored: tuple[str, dict[str, str]],
) -> None:
    url, _ = stored
    modes = load("failure_modes.yaml")["modes"]
    types = {a["id"]: a["type"] for a in load("factory.yaml")["assets"]}
    async with opened(url) as (engine, driver):
        orders = await table(
            engine,
            "SELECT run_id::text AS run_id, work_order_id, episode_id, asset_id, priority, "
            "status, required_skill, reason, confirmed_causes, repaired_causes, engineer_id, "
            "created_at, updated_at, sequence FROM work_orders",
        )
        changes = await table(
            engine,
            "SELECT run_id::text AS run_id, sequence, simulated_time, payload->>'note' AS note, "
            "payload->'work_order'->>'work_order_id' AS work_order_id FROM events "
            "WHERE event_type = 'WorkOrderChanged' ORDER BY run_id, sequence, index",
        )
        alerts = await raised_alerts(engine)
        nodes = await graph(
            driver,
            "MATCH (w:WorkOrder) RETURN properties(w) AS p, "
            "[(w)-[:FOR_MACHINE]->(m:Machine) | m.id] AS machine, "
            "[(w)-[:ASSIGNED_TO]->(e:Engineer) | e.id] AS assigned, "
            "[(w)-[:CONFIRMED_CAUSE]->(f:FailureMode) | f.id] AS confirmed, "
            "[(w)-[:ADDRESSES]->(a:Alert) | a.alert_id] AS addresses, "
            "[(w)-[:REPAIRS]->(c:Component) | c.id] AS repairs, "
            "[(w)-[:IN_RUN]->(r:SimulationRun) | r.run_id] AS runs",
        )
    latest = {(c["run_id"], c["work_order_id"]): c for c in changes}  # the last one wins
    episodes: dict[tuple[str, str], list[str]] = defaultdict(list)
    for a in alerts:
        episodes[(a["run_id"], a["alert"]["episode_id"])].append(a["alert"]["alert_id"])
    expected = {}
    for o in orders:
        key = (o["run_id"], o["work_order_id"])
        change = latest[key]
        assert (change["sequence"], change["simulated_time"]) == (o["sequence"], o["updated_at"])
        repairs = [
            f"{o['asset_id']}-{spec['component']}"
            for mode, spec in modes.items()
            if mode in o["confirmed_causes"]
            and spec["component"]
            and types[o["asset_id"]] in spec["asset_types"]
        ]
        properties = {
            "run_id": o["run_id"],
            "work_order_id": o["work_order_id"],
            "asset_id": o["asset_id"],
            "status": o["status"],
            "priority": o["priority"],
            "required_skill": o["required_skill"],
            "reason": o["reason"],
            "note": change["note"],
            "confirmed_causes": o["confirmed_causes"],
            "repaired_causes": o["repaired_causes"],
            "created_at": o["created_at"],
            "episode_id": o["episode_id"],
            "sequence": o["sequence"],
            "simulated_time": change["simulated_time"],
        }
        expected[key] = {
            "properties": present(properties),
            "machine": [o["asset_id"]],
            "assigned": [o["engineer_id"]] if o["engineer_id"] else [],
            "confirmed": sorted(set(o["confirmed_causes"])),
            "addresses": sorted(episodes[(o["run_id"], o["episode_id"])]),
            "repairs": sorted(set(repairs)),
            "runs": [o["run_id"]],
        }
    assert expected, "the fixture has work orders"
    for node in nodes:
        check_described("WorkOrder", node["p"], optional={"note"})
    found = {
        (n["p"]["run_id"], n["p"]["work_order_id"]): {
            "properties": plain(n["p"]),
            "machine": n["machine"],
            "assigned": n["assigned"],
            "confirmed": sorted(n["confirmed"]),
            "addresses": sorted(n["addresses"]),
            "repairs": sorted(n["repairs"]),
            "runs": n["runs"],
        }
        for n in nodes
    }
    assert len(found) == len(nodes)
    assert_same(found, expected, "WorkOrder")
    assert len({o["status"] for o in orders}) >= 2, "open and closed work orders"
    assert any(e["assigned"] for e in expected.values())
    assert any(e["addresses"] for e in expected.values())
    assert any(e["repairs"] for e in expected.values())


# --- Control actions ----------------------------------------------------------------------------


@in_loop
async def test_control_actions_are_the_applied_asset_commands(
    stored: tuple[str, dict[str, str]],
) -> None:
    """Membership from the commands table, details from the twin's decisions."""
    url, _ = stored
    async with opened(url) as (engine, driver):
        commands = await table(
            engine,
            "SELECT run_id::text AS run_id, command_id, origin, action, asset_id, parameters, "
            "status, reason, sequence, simulated_time FROM commands",
        )
        decisions = await table(
            engine,
            "SELECT run_id::text AS run_id, sequence, simulated_time, asset_id, correlation_id, "
            "payload FROM events WHERE event_type = 'ControlDecision'",
        )
        nodes = await graph(
            driver,
            "MATCH (c:ControlAction) RETURN properties(c) AS p, "
            "[(c)-[:TARGETS]->(m:Machine) | m.id] AS targets, "
            "[(c)-[:TRIGGERED_BY]->(a:Alert) | a.alert_id] AS triggered_by, "
            "[(c)-[:TRIGGERED_BY]->(a:Alert) | a.run_id] AS alert_runs, "
            "[(c)-[:IN_RUN]->(r:SimulationRun) | r.run_id] AS runs",
        )
    decided = {(d["run_id"], d["payload"]["command_id"]): d for d in decisions}
    expected = {}
    for c in commands:
        if c["origin"] not in ("TWIN", "OPERATOR") or c["action"] not in ASSET_COMMANDS:
            continue
        # A twin's command is shown when decided; one the plant refused is marked rejected.
        rejected = c["origin"] == "TWIN" and c["status"] == "REJECTED"
        if c["status"] != "APPLIED" and not rejected:
            continue
        key = (c["run_id"], c["command_id"])
        parameter = COMMAND_VALUE.get(c["action"])
        value = c["parameters"][parameter] if parameter else None
        if c["origin"] == "TWIN":
            d = decided[key]
            assert (d["payload"]["action"], d["asset_id"]) == (c["action"], c["asset_id"])
            assert d["payload"]["value"] == value
            properties = {
                "run_id": c["run_id"],
                "command_id": c["command_id"],
                "asset_id": c["asset_id"],
                "origin": "TWIN",
                "action": c["action"],
                "value": value,
                "reason": d["payload"]["reason"],
                "episode_id": d["correlation_id"],
                "rejected": rejected,
                **({"rejection": c["reason"]} if rejected else {}),
                "sequence": d["sequence"],  # when the twin decided, a step before it applied
                "simulated_time": d["simulated_time"],
            }
            alert = d["payload"]["alert_id"]
        else:
            properties = {
                "run_id": c["run_id"],
                "command_id": c["command_id"],
                "asset_id": c["asset_id"],
                "origin": "OPERATOR",
                "action": c["action"],
                "value": value,
                "reason": OPERATOR_REASON,
                "rejected": False,
                "sequence": c["sequence"],
                "simulated_time": c["simulated_time"],
            }
            alert = None
        expected[key] = {
            "properties": present(properties),
            "targets": [c["asset_id"]],
            "triggered_by": [alert] if alert else [],
            "alert_runs": [c["run_id"]] if alert else [],
            "runs": [c["run_id"]],
        }
    assert set(decided) <= set(expected), "a decision without an applied command"
    assert {k[1].split("-")[0] for k in expected} == {"TWIN", "OP"}
    for node in nodes:
        check_described("ControlAction", node["p"], optional={"value", "episode_id", "rejection"})
    found = {
        (n["p"]["run_id"], n["p"]["command_id"]): {
            "properties": plain(n["p"]),
            "targets": n["targets"],
            "triggered_by": n["triggered_by"],
            "alert_runs": n["alert_runs"],
            "runs": n["runs"],
        }
        for n in nodes
    }
    assert len(found) == len(nodes)
    assert_same(found, expected, "ControlAction")
    assert any(e["triggered_by"] for e in expected.values())


# --- Machine states -----------------------------------------------------------------------------


@in_loop
async def test_machine_states_are_the_latest_stored_state_and_when_it_began(
    stored: tuple[str, dict[str, str]],
) -> None:
    """The key is (operating_state, health, derated). The first two are in asset_states at every
    step; `derated` is in the snapshots, which are stored at every step that has events."""
    url, runs = stored
    async with opened(url) as (engine, driver):
        states = await table(
            engine,
            "SELECT run_id::text AS run_id, asset_id, sequence, simulated_time, operating_state, "
            "health FROM asset_states ORDER BY run_id, asset_id, sequence",
        )
        snapshots = await table(
            engine,
            "SELECT run_id::text AS run_id, sequence, snapshot->'machines' AS machines "
            "FROM snapshots ORDER BY run_id, sequence",
        )
        nodes = await graph(
            driver,
            "MATCH (s:MachineState) RETURN properties(s) AS p, "
            "[(s)-[:STATE_OF]->(m:Machine) | m.id] AS machine, "
            "[(s)-[:IN_RUN]->(r:SimulationRun) | r.run_id] AS runs",
        )
    derated: dict[tuple[str, str], list[tuple[int, bool]]] = defaultdict(list)
    for snapshot in snapshots:
        for machine in snapshot["machines"]:
            key = (snapshot["run_id"], machine["asset_id"])
            derated[key].append((snapshot["sequence"], bool(machine.get("derated"))))
    by_asset: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for row in states:
        by_asset[(row["run_id"], row["asset_id"])].append(row)
    expected = {}
    for key, rows in by_asset.items():
        marks, position, flag = derated[key], 0, False
        keyed = []
        for row in rows:
            while position < len(marks) and marks[position][0] <= row["sequence"]:
                flag = marks[position][1]
                position += 1
            keyed.append(((row["operating_state"], row["health"], flag), row))
        final = keyed[-1][0]
        start = len(keyed) - 1
        while start > 0 and keyed[start - 1][0] == final:
            start -= 1
        began = keyed[start][1]
        expected[key] = {
            "properties": {
                "run_id": key[0],
                "asset_id": key[1],
                "operating_state": final[0],
                "health": final[1],
                "derated": final[2],
                "sequence": began["sequence"],
                "simulated_time": began["simulated_time"],
            },
            "machine": [key[1]],
            "runs": [key[0]],
        }
    machines = len(load("factory.yaml")["assets"])
    assert len(expected) == machines * len(runs)
    for node in nodes:
        check_described("MachineState", node["p"])
    found = {
        (n["p"]["run_id"], n["p"]["asset_id"]): {
            "properties": plain(n["p"]),
            "machine": n["machine"],
            "runs": n["runs"],
        }
        for n in nodes
    }
    assert len(found) == len(nodes), "more than one state for a machine in a run"
    assert Counter(r for r, _ in found) == Counter(dict.fromkeys(runs.values(), machines))
    assert_same(found, expected, "MachineState")
    assert {e["properties"]["derated"] for e in expected.values()} == {True, False}


# --- Topology -----------------------------------------------------------------------------------


@in_loop
async def test_the_topology_is_the_configured_factory(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, _ = stored
    layout = load("factory.yaml")
    async with opened(url) as (_, driver):
        factories = await graph(driver, "MATCH (f:Factory) RETURN properties(f) AS p")
        areas = await graph(
            driver,
            "MATCH (a:Area) RETURN properties(a) AS p, "
            "[(a)-[:PART_OF]->(f:Factory) | f.id] AS factory",
        )
        machines = await graph(
            driver,
            "MATCH (m:Machine) RETURN properties(m) AS p, "
            "[(m)-[:LOCATED_IN]->(a:Area) | a.id] AS areas",
        )
        feeds = await graph(
            driver, "MATCH (a:Machine)-[:FEEDS]->(b:Machine) RETURN a.id AS a, b.id AS b"
        )
    assert [plain(f["p"]) for f in factories] == [
        {"id": layout["id"], "name": layout["name"], "config_version": config.version}
    ]
    check_described("Factory", factories[0]["p"])
    assert_same(
        {a["p"]["id"]: (plain(a["p"]), a["factory"]) for a in areas},
        {a["id"]: ({"id": a["id"], "name": a["name"]}, [layout["id"]]) for a in layout["areas"]},
        "Area",
    )
    assert_same(
        {m["p"]["id"]: (plain(m["p"]), m["areas"]) for m in machines},
        {
            a["id"]: ({"id": a["id"], "name": a["id"], "type": a["type"]}, [a["area"]])
            for a in layout["assets"]
        },
        "Machine",
    )
    for node in [*areas, *machines]:
        check_described("Machine" if "type" in node["p"] else "Area", node["p"])
    # Along the material flow: into a conveyor from its infeeds, and from the conveyor that
    # discharges into the assembly buffer to the robots that pick from it.
    robots = [a["id"] for a in layout["assets"] if a["type"] == "ROBOT"]
    flow = set()
    for conveyor_id, conveyor in layout["conveyors"].items():
        flow |= {(i["from_asset"], conveyor_id) for i in conveyor["infeeds"]}
        if conveyor["discharge_to"] == "ASSEMBLY-BUFFER":
            flow |= {(conveyor_id, robot) for robot in robots}
    assert len(feeds) == len(flow)
    assert {(f["a"], f["b"]) for f in feeds} == flow


@in_loop
async def test_components_and_failure_modes_are_the_configured_ones(
    stored: tuple[str, dict[str, str]],
) -> None:
    url, _ = stored
    modes = load("failure_modes.yaml")["modes"]
    assets = load("factory.yaml")["assets"]
    async with opened(url) as (_, driver):
        components = await graph(
            driver,
            "MATCH (c:Component) RETURN properties(c) AS p, "
            "[(m:Machine)-[:HAS_COMPONENT]->(c) | m.id] AS machines, "
            "[(c)-[:CAN_FAIL_WITH]->(f:FailureMode) | f.id] AS modes",
        )
        failure_modes = await graph(driver, "MATCH (f:FailureMode) RETURN properties(f) AS p")
    expected = {}
    for asset in assets:
        for component in COMPONENTS[AssetType(asset["type"])]:
            fails = [
                mode
                for mode, spec in modes.items()
                if spec["component"] == component and asset["type"] in spec["asset_types"]
            ]
            name = str(component).replace("_", " ").capitalize()
            expected[f"{asset['id']}-{component}"] = (
                {"id": f"{asset['id']}-{component}", "name": name, "type": str(component)},
                [asset["id"]],
                sorted(fails),
            )
    assert_same(
        {c["p"]["id"]: (plain(c["p"]), c["machines"], sorted(c["modes"])) for c in components},
        expected,
        "Component",
    )
    assert_same(
        {f["p"]["id"]: plain(f["p"]) for f in failure_modes},
        {
            mode: {
                "id": mode,
                "name": mode.replace("_", " ").capitalize(),
                "symptoms": spec["symptoms"],
                "required_skill": spec["required_skill"],
            }
            for mode, spec in modes.items()
        },
        "FailureMode",
    )
    for node in components:
        check_described("Component", node["p"])
    for node in failure_modes:
        check_described("FailureMode", node["p"])


@in_loop
async def test_sensors_monitor_their_machines_with_the_twins_limits(
    stored: tuple[str, dict[str, str]],
) -> None:
    url, _ = stored
    assets = load("factory.yaml")["assets"]
    specs = load("physics.yaml")["sensors"]
    limits = {
        (asset_type, rule["kind"]): rule
        for asset_type, rules in load("twin.yaml")["limits"].items()
        for rule in rules
    }
    async with opened(url) as (_, driver):
        sensors = await graph(
            driver,
            "MATCH (s:Sensor) RETURN properties(s) AS p, "
            "[(s)-[:MONITORS]->(m:Machine) | m.id] AS machines",
        )
    expected = {}
    for asset in assets:
        for spec in specs[asset["type"]]:
            sensor_id = f"{asset['id']}-{spec['suffix']}"
            limit = limits.get((asset["type"], spec["kind"]))
            properties = {
                "id": sensor_id,
                "name": sensor_id,
                "kind": spec["kind"],
                "unit": spec["unit"],
                "warning_limit": limit and limit["warning"],
                "critical_limit": limit and limit["critical"],
            }
            expected[sensor_id] = (present(properties), [asset["id"]])
    assert_same({s["p"]["id"]: (plain(s["p"]), s["machines"]) for s in sensors}, expected, "Sensor")
    for node in sensors:
        check_described("Sensor", node["p"], optional={"warning_limit", "critical_limit"})


@in_loop
async def test_engineers_have_their_skills_and_machines(
    stored: tuple[str, dict[str, str]],
) -> None:
    url, _ = stored
    engineers = load("factory.yaml")["engineers"]
    async with opened(url) as (_, driver):
        nodes = await graph(
            driver,
            "MATCH (e:Engineer) RETURN properties(e) AS p, "
            "[(e)-[:RESPONSIBLE_FOR]->(m:Machine) | m.id] AS machines",
        )
    assert_same(
        {n["p"]["id"]: (plain(n["p"]), sorted(n["machines"])) for n in nodes},
        {
            e["id"]: (
                {"id": e["id"], "name": e["name"], "skills": e["skills"]},
                sorted(e["responsible_for"]),
            )
            for e in engineers
        },
        "Engineer",
    )
    for node in nodes:
        check_described("Engineer", node["p"])


# --- Runs never mix -----------------------------------------------------------------------------


@in_loop
async def test_run_scoped_nodes_never_connect_to_another_run(
    stored: tuple[str, dict[str, str]],
) -> None:
    url, runs = stored
    async with opened(url) as (_, driver):
        crossing = await graph(
            driver,
            "MATCH (a)-[r]-(b) WHERE a.run_id IS NOT NULL AND b.run_id IS NOT NULL "
            "AND a.run_id <> b.run_id "
            "RETURN labels(a)[0] AS a, type(r) AS type, labels(b)[0] AS b, count(*) AS n",
        )
        homes = await graph(
            driver,
            "MATCH (n) WHERE any(l IN labels(n) WHERE l IN $labels) "
            "RETURN labels(n)[0] AS label, n.run_id AS run_id, "
            "[(n)-[:IN_RUN]->(r:SimulationRun) | r.run_id] AS runs",
            labels=list(RUN_SCOPED),
        )
        topology_with_runs = await graph(
            driver,
            "MATCH (n) WHERE n.run_id IS NOT NULL AND NOT any(l IN labels(n) WHERE l IN $labels) "
            "RETURN labels(n) AS labels, count(*) AS n",
            labels=[*RUN_SCOPED, "SimulationRun"],
        )
        neighbours = await graph(
            driver,
            "MATCH (a)-[r]->(b) WHERE a.run_id IS NOT NULL AND b.run_id IS NULL "
            "RETURN DISTINCT labels(a)[0] AS a, type(r) AS type, labels(b)[0] AS b",
        )
    assert crossing == []
    assert topology_with_runs == []
    assert homes, "run-scoped nodes"
    assert all(h["runs"] == [h["run_id"]] for h in homes), [h for h in homes if len(h["runs"]) != 1]
    assert {h["run_id"] for h in homes} == set(runs.values())
    allowed = {
        ("MachineState", "STATE_OF", "Machine"),
        ("Alert", "AFFECTS", "Machine"),
        ("Alert", "RAISED_BY", "Sensor"),
        ("Alert", "SUSPECTED_CAUSE", "FailureMode"),
        ("ControlAction", "TARGETS", "Machine"),
        ("WorkOrder", "FOR_MACHINE", "Machine"),
        ("WorkOrder", "ASSIGNED_TO", "Engineer"),
        ("WorkOrder", "CONFIRMED_CAUSE", "FailureMode"),
        ("WorkOrder", "REPAIRS", "Component"),
        ("MachineMetrics", "MEASURED_FOR", "Machine"),
        ("MachineStateHistory", "STATE_OF", "Machine"),
        ("SensorReading", "READING_OF", "Sensor"),
        ("Event", "OCCURRED_ON", "Machine"),
        ("Event", "INVOLVES_ENGINEER", "Engineer"),
        ("EngineerState", "STATE_OF", "Engineer"),
        ("Workpiece", "HELD_BY", "Machine"),
    }
    assert {(n["a"], n["type"], n["b"]) for n in neighbours} <= allowed


# --- The steps the validator knows ----------------------------------------------------------------


@in_loop
async def test_the_validator_knows_every_step_of_the_projected_graph(
    stored: tuple[str, dict[str, str]],
) -> None:
    """The validator refuses a step between two labels that ENDPOINTS doesn't list, as one that
    can only find nothing. That holds only if ENDPOINTS is the graph, and every node has one
    label: a node with two could be reached under either."""
    url, _ = stored
    async with opened(url) as (_, driver):
        steps = await graph(
            driver,
            "MATCH (a)-[r]->(b) "
            "RETURN DISTINCT labels(a)[0] AS a, type(r) AS type, labels(b)[0] AS b",
        )
        labelled = await graph(
            driver,
            "MATCH (n) WHERE NOT n:ProjectionMarker "
            "RETURN DISTINCT size(labels(n)) AS labels, count(*) AS n",
        )
    found: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for step in steps:
        found[step["type"]].add((step["a"], step["b"]))
    assert dict(found) == {name: set(pairs) for name, pairs in ENDPOINTS.items()}
    assert [row["labels"] for row in labelled] == [1]


# --- Generated queries, graded against PostgreSQL ------------------------------------------------


@in_loop
async def test_generated_queries_give_the_answers_of_the_tables(
    stored: tuple[str, dict[str, str]],
) -> None:
    """End to end: queries that pass the validator, run as the assistant runs them, and graded
    by eval/cypher_accuracy.py against answers computed from PostgreSQL alone."""
    url, runs = stored
    names = {e["id"]: e["name"] for e in load("factory.yaml")["engineers"]}
    async with opened(url) as (engine, driver):
        cases: list[tuple[str, str, list[list[Any]], bool]] = []
        for checkpoint in ("stopped", "jammed", "operated", "worn"):
            run = runs[checkpoint]
            per_machine = await table(
                engine,
                "SELECT asset_id, count(*) AS n FROM events WHERE event_type = 'AlertRaised' "
                "AND run_id = :run GROUP BY asset_id ORDER BY asset_id",
                run=run,
            )
            cases.append(
                (
                    run,
                    "MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m:Machine) "
                    "RETURN m.id AS machine, count(a) AS alerts ORDER BY machine",
                    [[r["asset_id"], r["n"]] for r in per_machine],
                    True,
                )
            )
            orders = await table(
                engine,
                "SELECT work_order_id, engineer_id, status FROM work_orders "
                "WHERE run_id = :run AND engineer_id IS NOT NULL",
                run=run,
            )
            cases.append(
                (
                    run,
                    "MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e:Engineer) "
                    "RETURN e.name AS engineer, w.status AS status, w",
                    [[o["work_order_id"], names[o["engineer_id"]], o["status"]] for o in orders],
                    False,
                )
            )
            operator = await table(
                engine,
                "SELECT count(*) AS n FROM commands WHERE origin = 'OPERATOR' "
                "AND status = 'APPLIED' AND run_id = :run",
                run=run,
            )
            cases.append(
                (
                    run,
                    "MATCH (c:ControlAction {run_id: $run_id, origin: 'OPERATOR'}) "
                    "RETURN count(c) AS actions",
                    [[operator[0]["n"]]],
                    True,
                )
            )
        results = []
        for run, query, expected, ordered in cases:
            rows, _ = await run_generated(driver, validate(query), run)
            results.append((query, run, compare(expected, rows, ordered)))
    assert [r for r in results if r[2] is not None] == []
    assert any(e for _, _, e, _ in cases if e and e[0][0] != 0), "the cases have answers"


@in_loop
async def test_the_pattern_for_past_problems_also_finds_those_that_are_over(
    stored: tuple[str, dict[str, str]],
) -> None:
    """The prompt's own queries, against alarms and downtime counted in PostgreSQL. A machine that
    was repaired must be among them: looking at its present state would miss it."""
    url, runs = stored
    over = 0
    async with opened(url) as (engine, driver):
        for run in runs.values():
            facts = await table(
                engine,
                "SELECT s.asset_id, s.down, coalesce(e.alarms, 0) AS alarms, s.healthy FROM "
                "(SELECT asset_id, count(*) FILTER (WHERE operating_state IN "
                "('STOPPED', 'MAINTENANCE')) AS down, (array_agg(health || operating_state "
                "ORDER BY sequence DESC))[1] = 'NORMALRUNNING' AS healthy "
                "FROM asset_states WHERE run_id = :run GROUP BY asset_id) s LEFT JOIN "
                "(SELECT asset_id, count(*) AS alarms FROM events WHERE run_id = :run "
                "AND event_type = 'AlertRaised' GROUP BY asset_id) e USING (asset_id) "
                "ORDER BY asset_id",
                run=run,
            )
            troubled = [f for f in facts if f["alarms"] or f["down"]]
            over += sum(f["healthy"] and f["alarms"] > 0 for f in troubled)
            rows, _ = await run_generated(driver, validate(PAST_PROBLEMS), run)
            assert rows == [
                {"machine": f["asset_id"], "alarms": f["alarms"], "downtime_s": f["down"]}
                for f in troubled
            ]
            one, _ = await run_generated(driver, validate(PAST_PROBLEMS_OF_ONE), run)
            cnc = next(f for f in facts if f["asset_id"] == "CNC-01")
            assert [r["had_problems"] for r in one] == [bool(cnc["alarms"] or cnc["down"])]
            jobs = await table(
                engine,
                "SELECT count(*) AS n, count(*) FILTER (WHERE asset_id = 'CNC-01') AS cnc, "
                "count(*) FILTER (WHERE status = 'COMPLETED') AS done "
                "FROM work_orders WHERE run_id = :run",
                run=run,
            )
            rows, _ = await run_generated(driver, validate(YES_OR_NO), run)
            assert rows == [{"had_a_job": jobs[0]["cnc"] > 0, "jobs": jobs[0]["cnc"]}]
            rows, _ = await run_generated(driver, validate(ALL_DONE), run)
            assert rows == [{"jobs": jobs[0]["n"], "completed": jobs[0]["done"]}]
    assert over, "some machine had problems and is healthy again"


@in_loop
async def test_the_prompts_queries_for_slowed_and_separate_periods_agree_with_the_tables(
    stored: tuple[str, dict[str, str]],
) -> None:
    url, runs = stored
    slowed = periods = 0
    async with opened(url) as (engine, driver):
        for run in runs.values():
            for asset in ("CNC-01", "CNC-03", "CONV-02", "ROBOT-02"):
                steps = await table(
                    engine,
                    "SELECT simulated_time AS at_s, operating_state AS state, "
                    "speed_setpoint_ratio AS speed FROM asset_states "
                    "WHERE run_id = :run AND asset_id = :asset ORDER BY sequence",
                    run=run,
                    asset=asset,
                )
                slow = [s["at_s"] for s in steps if s["state"] == "RUNNING" and s["speed"] < 1]
                last = max((n for n, s in enumerate(steps) if s["speed"] < 1), default=None)
                later = [] if last is None else steps[last + 1 :]
                full = [s["at_s"] for s in later if s["state"] == "RUNNING"]
                begins = sum(
                    s["state"] == "STARVED" and (n == 0 or steps[n - 1]["state"] != "STARVED")
                    for n, s in enumerate(steps)
                )

                async def one(query: str, run: str = run, asset: str = asset) -> Row:
                    checked = validate(query.replace("CNC-01", asset))
                    rows, _ = await run_generated(driver, checked, run)
                    return rows[0]

                assert await one(SLOWED_PERIOD) == {
                    "seconds_slowed": len(slow),
                    "from_s": min(slow, default=None),
                    "to_s": max(slow, default=None),
                }
                assert await one(BACK_AT_FULL_SPEED) == {"full_speed_s": min(full, default=None)}
                assert await one(SEPARATE_PERIODS) == {"periods": begins}
                slowed, periods = slowed + bool(slow and full), periods + (begins > 1)
    assert slowed and periods, "the fixture has a machine of each kind"


@in_loop
async def test_every_reference_query_returns_its_expected_rows(
    stored: tuple[str, dict[str, str]],
) -> None:
    """The evaluation's right answers to the generated-query questions were worked out from
    PostgreSQL and the configuration, never from the graph. Their reference queries, run as the
    assistant runs a model's query, must keep finding exactly those rows."""
    url, runs = stored
    questions = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))
    sections = ("generated", "generated_unseen", "generated_dev", "generated_test")
    items = [q for section in sections for q in questions[section]]
    assert len(items) > 70
    wrong = {}
    async with opened(url) as (_, driver):
        for item in items:
            rows, _ = await run_generated(
                driver, validate(item["cypher"]), runs[item["checkpoint"]]
            )
            why = compare(item["expected"], rows, bool(item.get("ordered")))
            if why is not None:
                wrong[item["id"]] = why
    assert wrong == {}


# --- A refused twin command -----------------------------------------------------------------------


def test_a_rejected_twin_command_reaches_the_graph(config: FactoryConfig) -> None:
    """The plant rejects a twin's StartAsset while the machine is locked out, and the twin
    handles that (twin.py _command_rejected). The fixture has no such case, so it is made here
    from a real decision and the step that acknowledges it."""
    session = SimulationSession(config, "cooling_failure")
    records = [session.step() for _ in range(150)]  # the first decision is at step 144
    decided = next(
        r for r in records if any(isinstance(e.payload, ControlDecision) for e in r.events)
    )
    decision = next(e.payload for e in decided.events if isinstance(e.payload, ControlDecision))
    acknowledging = next(
        r for r in records if any(c.command_id == decision.command_id for c in r.commands)
    )
    command = next(c for c in acknowledging.commands if c.command_id == decision.command_id)
    reason = "CNC-01 is locked out for maintenance"
    event = FactoryEvent(
        sequence=acknowledging.frame.sequence,
        index=len(acknowledging.events),
        simulated_time=acknowledging.frame.simulated_time,
        asset_id=command.asset_id or "",
        event_type="CommandRejected",
        correlation_id=None,
        payload=CommandRejected(command.command_id, reason),
    )
    rejected = replace(
        acknowledging,
        events=(*acknowledging.events, event),
        commands=(replace(command, status=AckStatus.REJECTED, reason=reason),),
    )
    before = records[records.index(acknowledging) - 1]
    decided_payload = step_payload(decided, {}) or {}
    assert any(
        c["command_id"] == decision.command_id for c in decided_payload["control_actions"]
    ), "the decision itself is projected"
    payload = step_payload(rejected, machine_keys(before)) or {}
    assert payload["control_rejected"] == [
        {
            "command_id": decision.command_id,
            "rejection": reason,
            "sequence": acknowledging.frame.sequence,
            "simulated_time": acknowledging.frame.simulated_time,
        }
    ], "the rejection reaches the outbox"
