"""The simulation session: one run, one clock, one owner of all runtime state."""

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Protocol

from factory.domain.commands import Command
from factory.domain.config import FactoryConfig
from factory.domain.observation import ObservationFrame
from factory.plant.plant import Plant
from factory.plant.truth import TruthSink


class Controller(Protocol):
    """The twin's side of the boundary: observations in, commands for the next step out."""

    def decide(self, frame: ObservationFrame) -> Sequence[Command]: ...


@dataclass(frozen=True, slots=True)
class RunInfo:
    run_id: str
    scenario_id: str
    seed: int
    config_version: str
    started_at_utc: str


@dataclass(frozen=True, slots=True)
class StepRecord:
    run_id: str
    recorded_at_utc: str
    frame: ObservationFrame


class SimulationSession:
    """Steps the plant, then the controller. Commands always take effect on the next step."""

    def __init__(
        self,
        config: FactoryConfig,
        scenario_id: str,
        *,
        seed: int | None = None,
        controller: Controller | None = None,
        truth: TruthSink | None = None,
    ) -> None:
        scenario = config.scenarios[scenario_id]
        self.plant = Plant(config, scenario, seed, truth)
        self.controller = controller
        self.run = RunInfo(
            run_id=str(uuid.uuid4()),
            scenario_id=scenario_id,
            seed=self.plant.seed,
            config_version=config.version,
            started_at_utc=_utc_now(),
        )
        self._queue: list[Command] = []

    @property
    def simulated_time(self) -> float:
        return self.plant.clock.now

    @property
    def dt_s(self) -> float:
        return self.plant.clock.dt

    def submit(self, command: Command) -> None:
        """Queue a command. It is accepted here, and applied (or rejected) by the next step."""
        self._queue.append(command)

    def step(self) -> StepRecord:
        commands, self._queue = self._queue, []
        frame = self.plant.step(commands)
        if self.controller is not None:
            self._queue.extend(self.controller.decide(frame))
        return StepRecord(self.run.run_id, _utc_now(), frame)


class OutcomeDigest:
    """Hash of every frame. Run IDs and wall-clock times are not part of a frame, so two runs with
    the same configuration, seed and commands have the same digest."""

    def __init__(self) -> None:
        self._hash = hashlib.sha256()

    def add(self, frame: ObservationFrame) -> None:
        self._hash.update(json.dumps(asdict(frame), sort_keys=True).encode())

    def hexdigest(self) -> str:
        return self._hash.hexdigest()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")
