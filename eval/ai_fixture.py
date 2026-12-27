"""The frozen fixture for the assistant: stored runs that ended at interesting moments.

From `cooling_failure`: `early` (step 121), when the twin suspects a cooling problem;
`stopped` (step 401), when CNC-01 is stopped and Ahmed is repairing it; `restarted`
(step 601), when CNC-01 runs again. `jammed`: CONV-01 has been stopped by a jam. `silent`:
CNC-02's temperature sensor sends nothing. `worn`: CNC-03 has been stopped to repair a worn
bearing. `operated`: an operator stopped CNC-02 twice, and a demo user broke CNC-03's cooling.

The runs are played into PostgreSQL with its own seed, then projected into Neo4j. The same
code, configuration and seed give the same fixture. Used by `ai_evaluation.py` and the tests.
"""

from collections.abc import Awaitable
from dataclasses import dataclass, field

from neo4j import AsyncDriver
from sqlalchemy.ext.asyncio import AsyncEngine

from factory.contract import models as m
from factory.contract.build import SnapshotBuilder
from factory.domain.commands import StartAsset, StopAsset
from factory.domain.config import FactoryConfig, FaultInjection
from factory.domain.enums import FailureMode
from factory.graph.projector import Projector
from factory.graph.queries import GraphQueries
from factory.persistence.history import History
from factory.persistence.projection import Outbox
from factory.persistence.store import PostgresRunStore
from factory.runtime.session import SimulationSession
from factory.runtime.store import RunEnd

CHECKPOINTS = {
    "early": ("cooling_failure", 121),
    "stopped": ("cooling_failure", 401),
    "restarted": ("cooling_failure", 601),
    "jammed": ("conveyor_jam", 201),
    "silent": ("sensor_dropout", 81),
    "worn": ("bearing_wear", 601),
    "operated": ("conveyor_jam", 111),
}
# Submitted before the given step of `operated`. The jam comes later.
OPERATED: dict[int, StopAsset | StartAsset | FaultInjection] = {
    10: StopAsset("OP-1", "CNC-02"),
    40: StartAsset("OP-2", "CNC-02"),
    50: FaultInjection(at_s=50, failure_mode=FailureMode.COOLING_FAILURE, asset_id="CNC-03"),
    80: StopAsset("OP-3", "CNC-02"),
    90: StopAsset("OP-4", "CNC-02"),
}


async def clear_graph(driver: AsyncDriver) -> None:
    """Clear the isolated test graph in batches, including runs with many telemetry edges."""
    for query in (
        "MATCH ()-[r]->() WITH r LIMIT 5000 DELETE r RETURN count(*) AS deleted",
        "MATCH (n) WITH n LIMIT 5000 DELETE n RETURN count(*) AS deleted",
    ):
        while True:
            records, _, _ = await driver.execute_query(query, database_="neo4j")
            if records[0]["deleted"] == 0:
                break


async def play(config: FactoryConfig, engine: AsyncEngine, name: str) -> str:
    """Stores one run of the checkpoint's scenario, ended there."""
    scenario, steps = CHECKPOINTS[name]
    store = PostgresRunStore(engine, SnapshotBuilder(config))
    session = SimulationSession(config, scenario)
    await store.start_run(session.run, None)
    for step in range(1, steps + 1):
        command = OPERATED.get(step) if name == "operated" else None
        if isinstance(command, FaultInjection):
            session.submit_fault("DEMO-1", command)
        elif command is not None:
            session.submit(command)
        record = session.step()
        await store.commit_step(session.run, record, session.floor())
    await store.end_run(RunEnd(session.run.run_id, "ENDED", "fixture"))
    return session.run.run_id


async def project(config: FactoryConfig, engine: AsyncEngine, driver: AsyncDriver) -> None:
    projector = Projector(driver, Outbox(engine), config)
    await projector.prepare()
    while await projector.project_batch():
        pass


async def build(config: FactoryConfig, engine: AsyncEngine, driver: AsyncDriver) -> dict[str, str]:
    """Checkpoint name → run ID. The graph must be empty, and the database fresh."""
    runs = {name: await play(config, engine, name) for name in CHECKPOINTS}
    await project(config, engine, driver)
    return runs


def projected() -> m.ProjectionStatus:
    """No active run, nothing waiting: every stored run is complete in the graph."""
    return m.ProjectionStatus(
        available=True,
        run_id=None,
        projected_sequence=None,
        lag_steps=None,
        lag_wall_s=0.0,
        pending_changes=0,
        updated_at_utc=None,
        error=None,
    )


@dataclass
class StoredSources:
    """The assistant's sources without a running backend: stored runs only."""

    config: FactoryConfig
    engine: AsyncEngine
    driver: AsyncDriver
    status: m.ProjectionStatus = field(default_factory=projected)
    graph_reads: int = 0

    def __post_init__(self) -> None:
        self.history = History(self.engine)
        self.graph = GraphQueries(self.driver)

    @property
    def generated_driver(self) -> AsyncDriver:
        return self.driver

    def active_run_id(self) -> str | None:
        return None

    def live_snapshot(self) -> m.Snapshot | None:
        return None

    def projection(self) -> m.ProjectionStatus:
        return self.status

    async def ask_graph[T](self, query: Awaitable[T]) -> tuple[T, m.ProjectionStatus]:
        self.graph_reads += 1
        return await query, self.status
