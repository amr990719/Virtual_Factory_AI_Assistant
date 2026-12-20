"""The one simulation owner: runs the sessions, commits every step, and only then publishes it.

If storage is unavailable, the step that couldn't be committed is kept and retried, and no further
step is computed. So at most one step is pending, and nobody sees it until it is durable.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from enum import StrEnum

from factory.domain.commands import AssetCommand, CommandOrigin, CommandRecord
from factory.domain.config import FactoryConfig, FaultInjection
from factory.domain.enums import AckStatus
from factory.domain.observation import FloorSnapshot

from .pacing import PacedRunner
from .session import RunInfo, SimulationSession, StepRecord
from .store import RunEnd, RunStore, RunTakenOver, StoreUnavailable

log = logging.getLogger(__name__)

MAX_QUEUED_COMMANDS = 50
RETRY_FIRST_S = 0.5
RETRY_LONGEST_S = 5.0


class OwnerState(StrEnum):
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    WAITING_FOR_STORAGE = "WAITING_FOR_STORAGE"
    HALTED = "HALTED"  # final: another backend took over, or the simulation failed
    STOPPED = "STOPPED"


class OwnerUnavailable(Exception):
    """The command can't be accepted in the owner's present state."""


class TooManyCommands(Exception):
    """The queue for the next step is full."""


class WrongRun(Exception):
    """The command was meant for a run that is over."""


@dataclass(frozen=True, slots=True)
class CommittedStep:
    run: RunInfo
    record: StepRecord
    floor: FloorSnapshot


@dataclass(frozen=True, slots=True)
class RunRequest:
    scenario_id: str
    seed: int | None
    paused: bool
    started: asyncio.Future[RunInfo]


class SimulationOwner:
    """`on_commit` and `on_status` are called on the event loop and must return quickly."""

    def __init__(
        self,
        config: FactoryConfig,
        store: RunStore,
        on_commit: Callable[[CommittedStep], None],
        on_status: Callable[[], None] = lambda: None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.config = config
        self.latest: CommittedStep | None = None
        self.storage_error: str | None = None
        self.halt_reason: str | None = None
        self._store = store
        self._on_commit = on_commit
        self._on_status = on_status
        self._sleep = sleep
        self._session: SimulationSession | None = None
        self._runner: PacedRunner | None = None
        self._pace = 1.0
        self._request: RunRequest | None = None
        self._starting = True  # until the first step of the requested run is committed
        self._uncommitted: StepRecord | None = None
        self._stopping = False

    # --- State ---

    @property
    def state(self) -> OwnerState:
        if self.halt_reason is not None:
            return OwnerState.HALTED
        if self._stopping:
            return OwnerState.STOPPED
        if self.storage_error is not None:
            return OwnerState.WAITING_FOR_STORAGE
        if self._runner is None or self.latest is None:
            return OwnerState.STARTING
        return OwnerState.PAUSED if self._runner.paused else OwnerState.RUNNING

    @property
    def paused(self) -> bool:
        return self._runner is not None and self._runner.paused

    @property
    def pace(self) -> float:
        return self._pace

    @property
    def dropped_wall_s(self) -> float:
        return self._runner.dropped_wall_s if self._runner is not None else 0.0

    @property
    def run_id(self) -> str | None:
        return self._session.run.run_id if self._session is not None else None

    @property
    def undecided_commands(self) -> tuple[CommandRecord, ...]:
        """Accepted, but their outcome isn't durable yet. Once halted, it never will be."""
        queued = self._session.queued_commands if self._session is not None else ()
        return queued + (self._uncommitted.commands if self._uncommitted is not None else ())

    # --- Requests, from any task on the same event loop ---

    def submit(self, command: AssetCommand, run_id: str | None = None) -> str:
        """Returns the run that will decide on the command at its next step."""
        session = self._accepting(run_id)
        session.submit(command)
        return session.run.run_id

    def submit_fault(
        self, command_id: str, fault: FaultInjection, run_id: str | None = None
    ) -> str:
        """Raises ValueError if the fault makes no sense for that asset."""
        session = self._accepting(run_id)
        session.submit_fault(command_id, fault)
        return session.run.run_id

    def _accepting(self, run_id: str | None) -> SimulationSession:
        session, _ = self._active()
        if run_id is not None and run_id != session.run.run_id:
            raise WrongRun(f"the active run is {session.run.run_id}")
        if len(session.queued_commands) >= MAX_QUEUED_COMMANDS:
            raise TooManyCommands(f"{MAX_QUEUED_COMMANDS} commands already wait for the next step")
        return session

    def _active(self) -> tuple[SimulationSession, PacedRunner]:
        if self.state in (OwnerState.HALTED, OwnerState.STOPPED):
            raise OwnerUnavailable(self.halt_reason or "the simulation has stopped")
        if self._session is None or self._runner is None or self._starting:
            raise OwnerUnavailable("a run is being started")
        return self._session, self._runner

    def pause(self) -> None:
        self._active()[1].pause()
        self._on_status()

    def resume(self) -> None:
        self._active()[1].resume()
        self._on_status()

    def single_step(self) -> None:
        runner = self._active()[1]
        if not runner.paused:
            raise OwnerUnavailable("single-step needs a paused simulation")
        runner.single_step()

    def set_pace(self, pace: float) -> None:
        self._active()[1].set_pace(pace)
        self._pace = pace
        self._on_status()

    def request_run(
        self, scenario_id: str, seed: int | None = None, paused: bool = False
    ) -> asyncio.Future[RunInfo]:
        """End the active run and start another. Resolves once its first step is committed."""
        if scenario_id not in self.config.scenarios:
            raise ValueError(f"unknown scenario {scenario_id!r}")
        _, runner = self._active()
        if self.storage_error is not None:
            raise OwnerUnavailable("storage is unavailable, so a run can't be started")
        started: asyncio.Future[RunInfo] = asyncio.get_running_loop().create_future()
        self._request = RunRequest(scenario_id, seed, paused, started)
        self._starting = True
        runner.stop()
        return started

    def stop(self) -> None:
        """End the active run in an orderly way, unless storage is unavailable."""
        self._stopping = True
        if self._runner is not None:
            self._runner.stop()

    # --- The owner's task ---

    async def run(self, scenario_id: str, seed: int | None = None, paused: bool = False) -> None:
        started: asyncio.Future[RunInfo] = asyncio.get_running_loop().create_future()
        request = RunRequest(scenario_id, seed, paused, started)
        previous: RunEnd | None = None
        try:
            if not await self._persist(self._store.prepare):
                return
            while True:
                await self._one_run(request, previous)
                assert self._session is not None
                ended = self._session.run.run_id
                dropped = self._dropped_commands()
                if self._stopping:
                    await self._finish(RunEnd(ended, "ENDED", "the backend was stopped", dropped))
                    return
                if self._request is None:
                    raise RuntimeError("the run ended, but nobody had asked for that")
                previous = RunEnd(ended, "ENDED", "a new run was started", dropped)
                request, self._request = self._request, None
        except RunTakenOver as error:
            self._halt(str(error))
            dropped = self._dropped_commands()
            if self._session is not None and dropped:  # otherwise there is nothing to add
                run_id = self._session.run.run_id
                await self._finish(RunEnd(run_id, "INTERRUPTED", str(error), dropped))
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.exception("the simulation failed")
            self._halt(f"the simulation failed: {type(error).__name__}: {error}")
            if self._session is not None:
                run_id = self._session.run.run_id
                reason, dropped = self.halt_reason or "", self._dropped_commands()
                await self._finish(RunEnd(run_id, "FAILED", reason, dropped))
        finally:
            self._stopping = True  # whatever the reason, nothing steps the simulation any more
            for pending in (request, self._request):
                if pending is not None and not pending.started.done():
                    pending.started.cancel()

    async def _one_run(self, request: RunRequest, previous: RunEnd | None) -> None:
        session = SimulationSession(self.config, request.scenario_id, seed=request.seed)
        if not await self._persist(lambda: self._store.start_run(session.run, previous)):
            self._session = session
            return
        runner = PacedRunner(session, self._pace, self._commit, sleep=self._sleep)
        self._session, self._runner = session, runner
        # The first step follows at once, also in a paused run, so there is something to show.
        await self._commit(session.step())
        if self._uncommitted is not None:
            return  # stopping
        if request.paused:
            runner.pause()
        self._starting = False
        if not request.started.done():
            request.started.set_result(session.run)
        self._on_status()
        if self._stopping:
            return
        await runner.run()

    async def _commit(self, record: StepRecord) -> None:
        assert self._session is not None
        session = self._session
        floor = session.floor()
        self._uncommitted = record
        if await self._persist(lambda: self._store.commit_step(session.run, record, floor)):
            self._uncommitted = None
            self.latest = CommittedStep(session.run, record, floor)
            self._on_commit(self.latest)

    async def _persist(self, operation: Callable[[], Awaitable[None]]) -> bool:
        """Retry until it works. False if the backend is stopping, and the step was given up."""
        delay = RETRY_FIRST_S
        while True:
            try:
                await operation()
            except StoreUnavailable as error:
                if self.storage_error is None:
                    log.error("storage is unavailable, the simulation waits: %s", error)
                self.storage_error = str(error)
                self._on_status()
                if self._stopping:
                    log.error("stopping with an uncommitted step, which is discarded")
                    return False
                await self._sleep(delay)
                delay = min(2 * delay, RETRY_LONGEST_S)
                continue
            if self.storage_error is not None:
                log.warning("storage is available again, the simulation continues")
                self.storage_error = None
                self._on_status()
            return True

    def _dropped_commands(self) -> tuple[CommandRecord, ...]:
        """What was accepted, but will never be decided on or stored."""
        return tuple(
            replace(c, status=AckStatus.REJECTED, reason="the run ended first")
            for c in self.undecided_commands
            if c.origin is not CommandOrigin.TWIN
        )

    async def _finish(self, end: RunEnd) -> None:
        """One attempt: the next start marks the run as interrupted if this fails."""
        try:
            await self._store.end_run(end)
        except Exception as error:
            log.error("the end of run %s was not recorded: %s", end.run_id, error)

    def _halt(self, reason: str) -> None:
        log.error("halted: %s", reason)
        self.halt_reason = reason
        self._on_status()
