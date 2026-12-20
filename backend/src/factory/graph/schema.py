"""Constraints, and the fixed topology from the configuration. See docs/graph-schema.md."""

from typing import Any, LiteralString

from neo4j import AsyncManagedTransaction, AsyncSession

from factory.domain.config import FactoryConfig
from factory.domain.enums import COMPONENTS, AssetType

TOPOLOGY_LABELS = ("Factory", "Area", "Machine", "Component", "Sensor", "Engineer", "FailureMode")
RUN_LABELS = ("SimulationRun", "MachineState", "Alert", "ControlAction", "WorkOrder")
MARKER_LABEL = "ProjectionMarker"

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
