"""Everything that runs in the backend process: the owner, the projector, retention and the hub."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Coroutine
from typing import Any, Literal

from neo4j import AsyncDriver, AsyncGraphDatabase

from factory.ai.assistant import Assistant
from factory.ai.settings import AiSettings, load_ai_settings
from factory.contract import models as m
from factory.contract.build import SnapshotBuilder
from factory.domain.commands import CommandRecord
from factory.domain.config import load_config
from factory.graph.projector import Projector
from factory.graph.queries import GraphQueries
from factory.persistence.engine import create_engine
from factory.persistence.history import History
from factory.persistence.projection import Outbox
from factory.persistence.retention import prune_telemetry
from factory.persistence.store import PostgresRunStore
from factory.runtime.owner import CommittedStep, OwnerState, SimulationOwner
from factory.runtime.store import StoreUnavailable

from .hub import LiveHub
from .settings import Settings

log = logging.getLogger(__name__)

RETENTION_EVERY_S = 60.0
STOP_WITHIN_S = 12.0
PROBE_TIMEOUT_S = 3.0


def create_driver(settings: Settings) -> AsyncDriver:
    return AsyncGraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password.get_secret_value()),
        connection_timeout=5,
        connection_acquisition_timeout=10,
        max_transaction_retry_time=5,
    )


def create_ai_driver(settings: Settings, ai: AiSettings) -> AsyncDriver | None:
    """A second login for generated queries, if one is configured."""
    if ai.neo4j_user is None or ai.neo4j_password is None:
        return None
    return AsyncGraphDatabase.driver(
        settings.neo4j_uri,
        auth=(ai.neo4j_user, ai.neo4j_password.get_secret_value()),
        connection_timeout=5,
        connection_acquisition_timeout=10,
        max_transaction_retry_time=0,
    )


class Backend:
    """Also the assistant's `Sources`: what it reads, and nothing that writes."""

    def __init__(self, settings: Settings, ai_settings: AiSettings | None = None) -> None:
        self.settings = settings
        self.config = load_config(settings.config_dir)
        if settings.scenario not in self.config.scenarios:
            raise ValueError(f"FACTORY_SCENARIO: unknown scenario {settings.scenario!r}")
        self._engine = create_engine(settings.database_url)
        self._driver = create_driver(settings)
        builder = SnapshotBuilder(self.config)
        self.history = History(self._engine)
        self.graph = GraphQueries(self._driver)
        self.projector = Projector(self._driver, Outbox(self._engine), self.config)
        self.hub = LiveHub(builder, self.status)
        self.owner = SimulationOwner(
            self.config,
            PostgresRunStore(self._engine, builder),
            on_commit=self._committed,
            on_status=self.hub.publish_status,
        )
        ai = ai_settings or load_ai_settings()
        self._ai_driver = create_ai_driver(settings, ai)
        self.assistant = Assistant(ai, self)
        self._last_commit: float | None = None
        self._database_ready = asyncio.Event()
        self._owner_task: asyncio.Task[None] | None = None
        self._tasks: list[asyncio.Task[None]] = []

    def start(self) -> None:
        """Returns at once. Databases that aren't there yet are waited for in the background."""
        self._owner_task = asyncio.create_task(self.owner.run(self.settings.scenario))
        self._tasks = [
            asyncio.create_task(self._once_ready(self.projector.run())),
            asyncio.create_task(self._once_ready(self._retain())),
        ]

    async def stop(self) -> None:
        self.owner.stop()
        if self._owner_task is not None:
            _, unfinished = await asyncio.wait({self._owner_task}, timeout=STOP_WITHIN_S)
            if unfinished:
                log.error("the simulation didn't stop in time, its run will count as interrupted")
                self._tasks.append(self._owner_task)
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self.assistant.close()
        if self._ai_driver is not None:
            await self._ai_driver.close()
        await self._driver.close()
        await self._engine.dispose()

    def _committed(self, step: CommittedStep) -> None:
        self._last_commit = time.monotonic()
        self._database_ready.set()
        self.hub.publish(step)
        self.projector.notify()

    async def _once_ready(self, work: Coroutine[Any, Any, None]) -> None:
        try:
            await self._database_ready.wait()
        except asyncio.CancelledError:
            work.close()
            raise
        await work

    async def _retain(self) -> None:
        while True:
            try:
                deleted = await prune_telemetry(
                    self._engine,
                    self.settings.telemetry_keep_runs,
                    self.settings.telemetry_keep_steps,
                )
                if deleted:
                    log.info("deleted old telemetry", extra={"rows": deleted})
            except StoreUnavailable as error:
                log.warning("old telemetry wasn't deleted: %s", error)
            except Exception:
                log.exception("old telemetry wasn't deleted")
            await asyncio.sleep(RETENTION_EVERY_S)

    # --- What clients see ---

    @property
    def generated_driver(self) -> AsyncDriver:
        return self._ai_driver or self._driver

    def active_run_id(self) -> str | None:
        latest = self.owner.latest
        return None if latest is None else latest.run.run_id

    def live_snapshot(self) -> m.Snapshot | None:
        return self.hub.latest

    def projection(self) -> m.ProjectionStatus:
        """The projector's last check, compared with the step that clients see now."""
        status, latest = self.projector.status, self.owner.latest
        if latest is None:
            return status
        projected = status.projected_sequence if status.run_id == latest.run.run_id else None
        lag = None if projected is None else max(0, latest.record.frame.sequence - projected)
        return status.model_copy(
            update={
                "run_id": latest.run.run_id,
                "projected_sequence": projected,
                "lag_steps": lag,
            }
        )

    async def ask_graph[T](self, query: Awaitable[T]) -> tuple[T, m.ProjectionStatus]:
        """The answer, and how far the graph was. Raises GraphUnavailable during a rebuild."""
        # Both are taken before the query, so they never claim too much.
        status, projected = self.projection(), self.projector.last_projected
        answer = await query
        await self.graph.check(projected)
        return answer, status

    def status(self) -> m.RuntimeStatus:
        owner = self.owner
        return m.RuntimeStatus(
            state=owner.state.value,
            paused=owner.paused,
            pace=owner.pace,
            problem=owner.halt_reason or owner.storage_error,
            dropped_wall_s=round(owner.dropped_wall_s, 3),
            projection=self.projection(),
            ai_mode=self.assistant.mode,
        )

    async def health(self) -> m.HealthReport:
        owner, latest = self.owner, self.owner.latest
        storage_error = owner.storage_error
        if storage_error is None:  # while paused, nothing else would notice
            try:
                async with asyncio.timeout(PROBE_TIMEOUT_S):
                    await self.history.ping()
            except (StoreUnavailable, TimeoutError) as error:
                storage_error = str(error) or f"no answer within {PROBE_TIMEOUT_S:g} s"
        simulating = owner.state in (OwnerState.RUNNING, OwnerState.PAUSED)
        graph = self.projection()
        status: Literal["ok", "degraded", "unavailable"] = "ok"
        if not simulating or storage_error is not None:
            status = "unavailable"
        elif not graph.available:
            status = "degraded"
        frame = latest.record.frame if latest else None
        age = None if self._last_commit is None else time.monotonic() - self._last_commit
        return m.HealthReport(
            status=status,
            simulation=m.SimulationHealth(
                ok=simulating,
                state=owner.state.value,
                problem=owner.halt_reason or owner.storage_error,
                run_id=latest.run.run_id if latest else None,
                sequence=frame.sequence if frame else None,
                simulated_time_s=frame.simulated_time if frame else None,
                last_commit_age_s=None if age is None else round(age, 3),
            ),
            persistence=m.ComponentHealth(ok=storage_error is None, error=storage_error),
            graph=graph,
            ai_mode=self.assistant.mode,
            live_clients=self.hub.clients,
        )

    async def command(self, command_id: str) -> m.CommandState | None:
        # In this order: a command that isn't waiting any more has been stored.
        waiting = [c for c in self.owner.undecided_commands if c.command_id == command_id]
        halted = self.owner.halt_reason
        if waiting and halted is None:
            return self._undecided(waiting[0], "QUEUED", None)
        stored = await self.history.command(command_id)
        if stored is None and waiting:  # nobody will decide on it any more
            return self._undecided(waiting[0], "REJECTED", halted)
        return stored

    def _undecided(
        self, record: CommandRecord, status: Literal["QUEUED", "REJECTED"], reason: str | None
    ) -> m.CommandState:
        run_id = self.owner.run_id
        assert run_id is not None
        return m.CommandState(
            command_id=record.command_id,
            run_id=run_id,
            origin=record.origin,
            action=record.action,
            asset_id=record.asset_id,
            parameters=record.parameters,
            status=status,
            reason=reason,
            decided_at_s=None,
            decided_sequence=None,
        )
