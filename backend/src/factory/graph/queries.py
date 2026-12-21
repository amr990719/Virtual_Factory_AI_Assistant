"""Read-only, parameterised queries. Run-specific data always needs a run ID.

`NEIGHBOURHOOD_*` serve the graph panel. The others are the reference queries of
docs/graph-schema.md, and the basis for the assistant's templates.
"""

from typing import Any, LiteralString

from neo4j import READ_ACCESS, AsyncDriver
from neo4j.exceptions import DriverError, Neo4jError

from factory.contract import models as m

from .projector import DATABASE

QUERY_TIMEOUT_S = 5.0
MAX_ROWS = 200

HOW_FAR: LiteralString = """
MATCH (p:ProjectionMarker {id: 'projection'}) RETURN p.last_outbox_id AS last_outbox_id
"""
ABNORMAL_SENSORS: LiteralString = """
MATCH (a:Alert {run_id: $run_id, active: true})-[:RAISED_BY]->(s:Sensor)-[:MONITORS]->(m:Machine)
MATCH (m)-[:LOCATED_IN]->(area:Area)
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m)
RETURN s.id AS sensor_id, s.kind AS kind, s.unit AS unit,
       s.warning_limit AS warning_limit, s.critical_limit AS critical_limit,
       m.id AS asset_id, area.name AS area,
       e.id AS engineer_id, e.name AS engineer,
       a.alert_id AS alert_id, a.severity AS severity, a.basis AS basis, a.message AS message,
       a.value AS value, a.threshold AS threshold, a.unit AS alert_unit,
       a.simulated_time AS raised_at_s
ORDER BY raised_at_s, sensor_id LIMIT $limit
"""
WHY: LiteralString = """
MATCH (c:ControlAction {run_id: $run_id})-[:TARGETS]->(m:Machine {id: $asset_id})
WHERE $action IS NULL OR c.action = $action
OPTIONAL MATCH (c)-[:TRIGGERED_BY]->(a:Alert)
RETURN c.command_id AS command_id, c.action AS action, c.value AS value, c.origin AS origin,
       c.reason AS reason, c.simulated_time AS decided_at_s,
       a.alert_id AS alert_id, a.severity AS severity, a.basis AS basis, a.message AS alert,
       a.value AS measured, a.threshold AS threshold, a.unit AS unit,
       [(a)-[:RAISED_BY]->(s:Sensor) | s.id] AS sensor_ids,
       [(a)-[:SUSPECTED_CAUSE]->(f:FailureMode) | f.id] AS suspected_causes,
       [(w:WorkOrder)-[:ADDRESSES]->(a) | w.work_order_id] AS work_order_ids,
       [(a)<-[:ADDRESSES]-(:WorkOrder)-[:CONFIRMED_CAUSE]->(f:FailureMode) | f.id]
           AS confirmed_causes
ORDER BY decided_at_s DESC, command_id DESC LIMIT $limit
"""
DOWNSTREAM: LiteralString = """
MATCH path = (:Machine {id: $asset_id})-[:FEEDS*1..10]->(m:Machine)
WITH m, min(length(path)) AS distance
MATCH (m)-[:LOCATED_IN]->(area:Area)
RETURN m.id AS asset_id, m.type AS type, area.name AS area, distance
ORDER BY distance, asset_id LIMIT $limit
"""

# The machine's fixed surroundings: two steps for the factory and failure modes, otherwise one.
NEIGHBOURHOOD_TOPOLOGY: LiteralString = """
MATCH (m:Machine {id: $asset_id})
CALL (m) {
    MATCH (m)-[r:LOCATED_IN|HAS_COMPONENT|FEEDS]-(n) RETURN r
  UNION
    MATCH (m)<-[r:MONITORS|RESPONSIBLE_FOR]-(n) RETURN r
  UNION
    MATCH (m)-[:LOCATED_IN]->(:Area)-[r:PART_OF]->(:Factory) RETURN r
  UNION
    MATCH (m)-[:HAS_COMPONENT]->(:Component)-[r:CAN_FAIL_WITH]->(:FailureMode) RETURN r
}
RETURN startNode(r) AS source, type(r) AS type, endNode(r) AS target
LIMIT $limit
"""
# What is going on at the machine in this run: its state, active alerts, open work orders and
# the latest actions, and how they are connected.
NEIGHBOURHOOD_RUN: LiteralString = """
MATCH (m:Machine {id: $asset_id})
CALL (m) {
    MATCH (n:MachineState {run_id: $run_id})-[:STATE_OF]->(m) RETURN n
  UNION
    MATCH (n:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m) RETURN n
  UNION
    MATCH (n:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
    WHERE NOT n.status IN ['COMPLETED', 'NO_FAULT_FOUND'] RETURN n
  UNION
    MATCH (n:ControlAction {run_id: $run_id})-[:TARGETS]->(m)
    WITH n ORDER BY n.simulated_time DESC LIMIT 5 RETURN n
}
WITH m, collect(n) AS current
UNWIND current AS n
MATCH (n)-[r]->(other)
WHERE other = m OR other IN current OR other:Engineer OR other:FailureMode OR other:Sensor
   OR other:Component
RETURN n AS source, type(r) AS type, other AS target
LIMIT $limit
"""

IDENTITY = {
    "SimulationRun": "run_id",
    "MachineState": "asset_id",
    "Alert": "alert_id",
    "ControlAction": "command_id",
    "WorkOrder": "work_order_id",
}
CAPTION = {
    "MachineState": "operating_state",
    "Alert": "message",
    "ControlAction": "action",
    "WorkOrder": "status",
}
HIDDEN = {"version"}


class GraphUnavailable(Exception):
    """Neo4j can't answer now. Nothing else depends on it."""


class GraphQueries:
    def __init__(self, driver: AsyncDriver) -> None:
        self._driver = driver

    async def read(self, statement: LiteralString, **parameters: Any) -> list[dict[str, Any]]:
        """Rows with values only; nodes become dictionaries with their label and properties."""
        try:
            async with (
                self._driver.session(database=DATABASE, default_access_mode=READ_ACCESS) as session,
                await session.begin_transaction(timeout=QUERY_TIMEOUT_S) as transaction,
            ):
                result = await transaction.run(statement, parameters)
                keys = result.keys()
                return [{key: _plain(record[key]) for key in keys} async for record in result]
        except (Neo4jError, DriverError, OSError) as error:
            raise GraphUnavailable(f"{type(error).__name__}: {error}") from error

    async def check(self, projected: int) -> None:
        """Raises GraphUnavailable unless the graph has everything up to this outbox entry.

        Asked after a query, this tells whether a rebuild had emptied the graph under it.
        """
        rows = await self.read(HOW_FAR)
        if not rows or rows[0]["last_outbox_id"] < projected:
            raise GraphUnavailable("the graph is being rebuilt")

    async def abnormal_sensors(self, run_id: str) -> list[dict[str, Any]]:
        return await self.read(ABNORMAL_SENSORS, run_id=run_id, limit=MAX_ROWS)

    async def why(
        self, run_id: str, asset_id: str, action: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Control actions on this asset, newest first, with the chain of reasons behind each."""
        return await self.read(WHY, run_id=run_id, asset_id=asset_id, action=action, limit=limit)

    async def downstream(self, asset_id: str) -> list[dict[str, Any]]:
        return await self.read(DOWNSTREAM, asset_id=asset_id, limit=MAX_ROWS)

    async def neighbourhood(
        self, asset_id: str, run_id: str | None
    ) -> tuple[list[m.GraphNode], list[m.GraphEdge]]:
        rows = await self.read(NEIGHBOURHOOD_TOPOLOGY, asset_id=asset_id, limit=MAX_ROWS)
        if not rows:
            raise GraphUnavailable("the graph has no such asset yet")
        if run_id is not None:
            rows += await self.read(
                NEIGHBOURHOOD_RUN, asset_id=asset_id, run_id=run_id, limit=MAX_ROWS
            )
        nodes: dict[str, m.GraphNode] = {}
        edges = []
        for row in rows:
            source, target = _graph_node(row["source"]), _graph_node(row["target"])
            nodes.setdefault(source.node_id, source)
            nodes.setdefault(target.node_id, target)
            edges.append(
                m.GraphEdge(source=source.node_id, target=target.node_id, type=row["type"])
            )
        return list(nodes.values()), edges


def _graph_node(node: dict[str, Any]) -> m.GraphNode:
    label, properties = node["label"], node["properties"]
    identity = properties[IDENTITY.get(label, "id")]
    caption = properties.get(CAPTION.get(label, "name")) or identity
    shown = {k: v for k, v in sorted(properties.items()) if k not in HIDDEN}
    return m.GraphNode(
        node_id=f"{label}:{identity}", label=label, caption=str(caption), properties=shown
    )


def _plain(value: Any) -> Any:
    if hasattr(value, "labels"):
        (label,) = value.labels
        return {"label": label, "properties": dict(value)}
    return value
