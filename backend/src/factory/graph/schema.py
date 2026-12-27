"""Constraints, and the fixed topology from the configuration. See docs/graph-schema.md."""

from typing import Any, LiteralString

from neo4j import AsyncManagedTransaction, AsyncSession

from factory.domain.config import FactoryConfig
from factory.domain.enums import COMPONENTS, AssetType

TOPOLOGY_LABELS = ("Factory", "Area", "Machine", "Component", "Sensor", "Engineer", "FailureMode")
RUN_LABELS = (
    "SimulationRun",
    "MachineState",
    "Alert",
    "ControlAction",
    "WorkOrder",
    "MachineMetrics",
    "MachineStateHistory",
    "SensorReading",
    "Event",
    "ProductionState",
    "EngineerState",
    "BufferState",
    "Workpiece",
)
MARKER_LABEL = "ProjectionMarker"

STATE_PROPERTIES = frozenset(
    [
        "run_id",
        "asset_id",
        "sequence",
        "simulated_time",
        "operating_state",
        "health",
        "speed_setpoint_ratio",
        "speed_actual_ratio",
        "load",
        "power_w",
        "coolant_boost",
        "downtime_s",
        "energy_kwh",
    ]
)

# Public properties of nodes available to graph queries. Graph-truth tests check these against
# the projected data and the schema given to the model. The run nodes also carry internal version.
NODE_PROPERTIES: dict[str, frozenset[str]] = {
    "Factory": frozenset(["id", "name", "config_version"]),
    "Area": frozenset(["id", "name"]),
    "Machine": frozenset(["id", "name", "type"]),
    "Component": frozenset(["id", "name", "type"]),
    "Sensor": frozenset(["id", "name", "kind", "unit", "warning_limit", "critical_limit"]),
    "Engineer": frozenset(["id", "name", "skills"]),
    "FailureMode": frozenset(["id", "name", "symptoms", "required_skill"]),
    "SimulationRun": frozenset(
        [
            "run_id",
            "scenario_id",
            "seed",
            "status",
            "started_at_utc",
            "ended_at_utc",
            "last_sequence",
            "simulated_time",
            "readings_from_sequence",
            "states_from_sequence",
            "readings_from_s",
            "states_from_s",
            "snapshot_sequence",
        ]
    ),
    "MachineState": frozenset(
        ["run_id", "asset_id", "operating_state", "health", "derated", "sequence", "simulated_time"]
    ),
    "Alert": frozenset(
        [
            "run_id",
            "alert_id",
            "asset_id",
            "kind",
            "severity",
            "basis",
            "message",
            "value",
            "expected",
            "threshold",
            "unit",
            "active",
            "cleared_at",
            "clear_reason",
            "episode_id",
            "sequence",
            "simulated_time",
        ]
    ),
    "ControlAction": frozenset(
        [
            "run_id",
            "command_id",
            "asset_id",
            "origin",
            "action",
            "value",
            "reason",
            "episode_id",
            "rejected",
            "rejection",
            "sequence",
            "simulated_time",
        ]
    ),
    "WorkOrder": frozenset(
        [
            "run_id",
            "work_order_id",
            "asset_id",
            "status",
            "priority",
            "required_skill",
            "reason",
            "note",
            "confirmed_causes",
            "repaired_causes",
            "created_at",
            "episode_id",
            "sequence",
            "simulated_time",
        ]
    ),
    "MachineMetrics": STATE_PROPERTIES,
    "MachineStateHistory": STATE_PROPERTIES,
    "SensorReading": frozenset(
        [
            "run_id",
            "sensor_id",
            "sequence",
            "simulated_time",
            "value",
            "quality",
            "sampled_at",
            "expected",
        ]
    ),
    "Event": frozenset(
        [
            "run_id",
            "event_id",
            "asset_id",
            "event_type",
            "sequence",
            "event_index",
            "simulated_time",
            "recorded_at_utc",
            "correlation_id",
            "summary",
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
            "previous_health",
            "current_health",
            "work_order_id",
            "engineer_id",
            "work_order_status",
            "priority",
            "note",
            "progress",
            "failure_modes",
            "allowed",
            "failed_checks",
            "expected",
            "kind",
            "severity",
            "basis",
            "unit",
            "outcome",
        ]
    ),
    "ProductionState": frozenset(
        [
            "run_id",
            "sequence",
            "simulated_time",
            "parts_created",
            "parts_finished",
            "parts_scrapped",
            "work_in_progress",
            "throughput_per_hour",
            "energy_kwh",
        ]
    ),
    "EngineerState": frozenset(
        [
            "run_id",
            "engineer_id",
            "name",
            "phase",
            "x_m",
            "y_m",
            "work_order_id",
            "asset_id",
            "phase_started_at_s",
            "phase_ends_at_s",
            "sequence",
            "simulated_time",
        ]
    ),
    "BufferState": frozenset(
        ["run_id", "buffer_id", "count", "capacity", "sequence", "simulated_time"]
    ),
    "Workpiece": frozenset(
        [
            "run_id",
            "part_id",
            "stage",
            "owner_id",
            "slot",
            "position_m",
            "progress",
            "sequence",
            "simulated_time",
        ]
    ),
}

CONSTRAINTS: tuple[LiteralString, ...] = (
    "CREATE CONSTRAINT factory_id IF NOT EXISTS FOR (n:Factory) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT area_id IF NOT EXISTS FOR (n:Area) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT machine_id IF NOT EXISTS FOR (n:Machine) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT component_id IF NOT EXISTS FOR (n:Component) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT sensor_id IF NOT EXISTS FOR (n:Sensor) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT engineer_id IF NOT EXISTS FOR (n:Engineer) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT failure_mode_id IF NOT EXISTS FOR (n:FailureMode) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT run_id IF NOT EXISTS FOR (n:SimulationRun) REQUIRE n.run_id IS UNIQUE",
    "CREATE CONSTRAINT machine_state_key IF NOT EXISTS FOR (n:MachineState) "
    "REQUIRE (n.run_id, n.asset_id) IS UNIQUE",
    "CREATE CONSTRAINT alert_key IF NOT EXISTS FOR (n:Alert) "
    "REQUIRE (n.run_id, n.alert_id) IS UNIQUE",
    "CREATE CONSTRAINT control_action_key IF NOT EXISTS FOR (n:ControlAction) "
    "REQUIRE (n.run_id, n.command_id) IS UNIQUE",
    "CREATE CONSTRAINT work_order_key IF NOT EXISTS FOR (n:WorkOrder) "
    "REQUIRE (n.run_id, n.work_order_id) IS UNIQUE",
    "CREATE CONSTRAINT marker_id IF NOT EXISTS FOR (n:ProjectionMarker) REQUIRE n.id IS UNIQUE",
    "CREATE INDEX alert_episode IF NOT EXISTS FOR (n:Alert) ON (n.run_id, n.episode_id)",
    "CREATE INDEX work_order_episode IF NOT EXISTS FOR (n:WorkOrder) ON (n.run_id, n.episode_id)",
    "CREATE CONSTRAINT machine_metrics_key IF NOT EXISTS FOR (n:MachineMetrics) "
    "REQUIRE (n.run_id, n.asset_id) IS UNIQUE",
    "CREATE CONSTRAINT machine_history_key IF NOT EXISTS FOR (n:MachineStateHistory) "
    "REQUIRE (n.run_id, n.asset_id, n.sequence) IS UNIQUE",
    "CREATE CONSTRAINT sensor_reading_key IF NOT EXISTS FOR (n:SensorReading) "
    "REQUIRE (n.run_id, n.sensor_id, n.sequence) IS UNIQUE",
    "CREATE CONSTRAINT event_key IF NOT EXISTS FOR (n:Event) "
    "REQUIRE (n.run_id, n.event_id) IS UNIQUE",
    "CREATE CONSTRAINT production_state_key IF NOT EXISTS FOR (n:ProductionState) "
    "REQUIRE n.run_id IS UNIQUE",
    "CREATE CONSTRAINT engineer_state_key IF NOT EXISTS FOR (n:EngineerState) "
    "REQUIRE (n.run_id, n.engineer_id) IS UNIQUE",
    "CREATE CONSTRAINT buffer_state_key IF NOT EXISTS FOR (n:BufferState) "
    "REQUIRE (n.run_id, n.buffer_id) IS UNIQUE",
    "CREATE CONSTRAINT workpiece_key IF NOT EXISTS FOR (n:Workpiece) "
    "REQUIRE (n.run_id, n.part_id) IS UNIQUE",
    "CREATE INDEX reading_time IF NOT EXISTS FOR (n:SensorReading) "
    "ON (n.run_id, n.sensor_id, n.simulated_time)",
    "CREATE INDEX reading_sequence IF NOT EXISTS FOR (n:SensorReading) ON (n.run_id, n.sequence)",
    "CREATE INDEX state_history_time IF NOT EXISTS FOR (n:MachineStateHistory) "
    "ON (n.run_id, n.asset_id, n.simulated_time)",
    "CREATE INDEX state_history_sequence IF NOT EXISTS FOR (n:MachineStateHistory) "
    "ON (n.run_id, n.sequence)",
    "CREATE INDEX event_time IF NOT EXISTS FOR (n:Event) "
    "ON (n.run_id, n.asset_id, n.simulated_time)",
)

# Repeating this changes nothing. It doesn't remove anything either: after a change of the
# configuration the projector rebuilds the graph.
SEED: tuple[LiteralString, ...] = (
    "MERGE (f:Factory {id: $factory.id}) SET f += $factory",
    """
    UNWIND $areas AS row
    MERGE (a:Area {id: row.id}) SET a += row
    WITH a MATCH (f:Factory {id: $factory.id}) MERGE (a)-[:PART_OF]->(f)
    """,
    """
    UNWIND $machines AS row
    MERGE (m:Machine {id: row.id}) SET m.name = row.id, m.type = row.type
    WITH m, row MATCH (a:Area {id: row.area_id}) MERGE (m)-[:LOCATED_IN]->(a)
    """,
    "UNWIND $failure_modes AS row MERGE (f:FailureMode {id: row.id}) SET f += row",
    """
    UNWIND $components AS row
    MERGE (c:Component {id: row.id}) SET c.name = row.name, c.type = row.type
    WITH c, row MATCH (m:Machine {id: row.machine_id}) MERGE (m)-[:HAS_COMPONENT]->(c)
    WITH c, row UNWIND row.failure_modes AS mode
    MATCH (f:FailureMode {id: mode}) MERGE (c)-[:CAN_FAIL_WITH]->(f)
    """,
    """
    UNWIND $sensors AS row
    MERGE (s:Sensor {id: row.id}) SET s += row.properties
    WITH s, row MATCH (m:Machine {id: row.machine_id}) MERGE (s)-[:MONITORS]->(m)
    """,
    """
    UNWIND $engineers AS row
    MERGE (e:Engineer {id: row.id}) SET e.name = row.name, e.skills = row.skills
    WITH e, row UNWIND row.responsible_for AS machine_id
    MATCH (m:Machine {id: machine_id}) MERGE (e)-[:RESPONSIBLE_FOR]->(m)
    """,
    """
    UNWIND $feeds AS row
    MATCH (a:Machine {id: row.source}), (b:Machine {id: row.target}) MERGE (a)-[:FEEDS]->(b)
    """,
)


def topology(config: FactoryConfig) -> dict[str, Any]:
    """The seed's parameters."""
    layout = config.layout
    robots = [a.id for a in layout.assets if a.type is AssetType.ROBOT]
    feeds = []
    for conveyor_id, conveyor in layout.conveyors.items():
        feeds += [{"source": i.from_asset, "target": conveyor_id} for i in conveyor.infeeds]
        if conveyor.discharge_to == "ASSEMBLY-BUFFER":
            feeds += [{"source": conveyor_id, "target": robot} for robot in robots]
    limits = {(t, r.kind): r for t, rules in config.twin.limits.items() for r in rules}
    sensors = []
    for s in config.sensors():
        limit = limits.get((config.asset(s.asset_id).type, s.spec.kind))
        properties = {
            "name": s.id,
            "kind": str(s.spec.kind),
            "unit": s.spec.unit,
            "warning_limit": limit.warning if limit else None,
            "critical_limit": limit.critical if limit else None,
        }
        sensors.append({"id": s.id, "machine_id": s.asset_id, "properties": properties})
    modes = config.failures.modes
    return {
        "factory": {"id": layout.id, "name": layout.name, "config_version": config.version},
        "areas": [{"id": a.id, "name": a.name} for a in layout.areas],
        "machines": [{"id": a.id, "type": str(a.type), "area_id": a.area} for a in layout.assets],
        "failure_modes": [
            {
                "id": str(mode),
                "name": str(mode).replace("_", " ").capitalize(),
                "symptoms": list(spec.symptoms),
                "required_skill": spec.required_skill,
            }
            for mode, spec in modes.items()
        ],
        "components": [
            {
                "id": f"{a.id}-{component}",
                "name": str(component).replace("_", " ").capitalize(),
                "type": str(component),
                "machine_id": a.id,
                "failure_modes": [
                    str(mode)
                    for mode, spec in modes.items()
                    if spec.component is component and a.type in spec.asset_types
                ],
            }
            for a in layout.assets
            for component in COMPONENTS[a.type]
        ],
        "sensors": sensors,
        "engineers": [
            {
                "id": e.id,
                "name": e.name,
                "skills": list(e.skills),
                "responsible_for": list(e.responsible_for),
            }
            for e in layout.engineers
        ],
        "feeds": feeds,
    }


async def create_constraints(session: AsyncSession) -> None:
    for statement in CONSTRAINTS:
        await (await session.run(statement)).consume()


async def seed(session: AsyncSession, config: FactoryConfig) -> None:
    parameters = topology(config)

    async def work(tx: AsyncManagedTransaction) -> None:
        for statement in SEED:
            await (await tx.run(statement, parameters)).consume()

    await session.execute_write(work)
