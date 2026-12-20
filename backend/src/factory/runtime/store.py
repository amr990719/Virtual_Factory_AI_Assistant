"""What the simulation owner needs from durable storage. It knows nothing about databases."""

from dataclasses import dataclass
from typing import Protocol

from factory.domain.commands import CommandRecord
from factory.domain.observation import FloorSnapshot

from .session import RunInfo, StepRecord


class StoreUnavailable(Exception):
    """Storage can't be reached, or can't write now. Trying again later is safe."""


class RunTakenOver(Exception):
    """Another backend has started a run. This one must stop."""


@dataclass(frozen=True, slots=True)
class RunEnd:
    run_id: str
    status: str  # ENDED, FAILED or INTERRUPTED
    reason: str
    dropped_commands: tuple[CommandRecord, ...] = ()


class RunStore(Protocol):
    """Each method is one transaction, and repeating a call that may have worked is harmless."""

    async def prepare(self) -> None:
        """Bring the storage itself up to date. Called once, before anything else."""

    async def start_run(self, run: RunInfo, previous: RunEnd | None) -> None:
        """Close the previous run and open this one."""

    async def commit_step(self, run: RunInfo, record: StepRecord, floor: FloorSnapshot) -> None: ...

    async def end_run(self, end: RunEnd) -> None:
        """If the run has ended already, only its dropped commands are added."""
