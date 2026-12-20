"""The simulation session: one run, one clock, one owner of all runtime state."""

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from factory.domain.commands import AssetCommand, Command, SetCoolantBoost, SetSpeed
from factory.domain.config import FactoryConfig
from factory.domain.events import FactoryEvent, TwinSnapshot
from factory.domain.knowledge import TwinKnowledge
from factory.domain.observation import ObservationFrame
from factory.plant.plant import Plant
from factory.plant.truth import TruthSink
from factory.twin.twin import DigitalTwin


@dataclass(frozen=True, slots=True)
class RunInfo:
    run_id: str
    scenario_id: str
    seed: int
    config_version: str
    started_at_utc: str


@dataclass(frozen=True, slots=True)
class OperatorCommand:
    """What an operator asked for. If it wasn't rejected, the frame has the plant's answer."""

    command_id: str
    action: str
    asset_id: str
    value: float | None
    rejected: str | None  # why the twin's interlocks refused it


@dataclass(frozen=True, slots=True)
class StepRecord:
    run_id: str
    recorded_at_utc: str
    frame: ObservationFrame
    twin: TwinSnapshot | None
    events: tuple[FactoryEvent, ...]
    operator_commands: tuple[OperatorCommand, ...]


class SimulationSession:
    """Steps the plant, then the twin. The twin's commands always take effect on the next step.

    Set `closed_loop` to False to run the plant alone, without a twin.
    """

    def __init__(
        self,
        config: FactoryConfig,
        scenario_id: str,
        *,
        seed: int | None = None,
        truth: TruthSink | None = None,
        closed_loop: bool = True,
    ) -> None:
        scenario = config.scenarios[scenario_id]
        self.plant = Plant(config, scenario, seed, truth)
        knowledge = TwinKnowledge.from_config(config, scenario.early_inspection)
        self.twin = DigitalTwin(knowledge) if closed_loop else None
        self.run = RunInfo(
            run_id=str(uuid.uuid4()),
            scenario_id=scenario_id,
            seed=self.plant.seed,
            config_version=config.version,
            started_at_utc=_utc_now(),
        )
        self._operator_queue: list[AssetCommand] = []
        self._twin_queue: tuple[Command, ...] = ()

    @property
    def simulated_time(self) -> float:
        return self.plant.clock.now

    @property
    def dt_s(self) -> float:
        return self.plant.clock.dt

    def submit(self, command: AssetCommand) -> None:
        """Queue an operator's command. The next step applies or rejects it."""
        self._operator_queue.append(command)

    def step(self) -> StepRecord:
        accepted, operator_commands = self._screen_operator_commands()
        # The twin has already decided on its own commands, and screened the operator's with
        # those decisions in mind. So the operator's come last, and a stop always holds.
        frame = self.plant.step([*self._twin_queue, *accepted])
        events: tuple[FactoryEvent, ...] = ()
        snapshot = None
        if self.twin is not None:
            output = self.twin.observe(frame)
            self._twin_queue = output.commands
            events, snapshot = output.events, output.snapshot
        return StepRecord(self.run.run_id, _utc_now(), frame, snapshot, events, operator_commands)

    def _screen_operator_commands(
        self,
    ) -> tuple[list[AssetCommand], tuple[OperatorCommand, ...]]:
        accepted, records = [], []
        for command in self._operator_queue:
            rejected = self.twin.screen(command) if self.twin is not None else None
            if rejected is None:
                accepted.append(command)
            value = None
            if isinstance(command, SetSpeed):
                value = command.speed_ratio
            elif isinstance(command, SetCoolantBoost):
                value = command.boost
            action = type(command).__name__
            records.append(
                OperatorCommand(command.command_id, action, command.asset_id, value, rejected)
            )
        self._operator_queue = []
        return accepted, tuple(records)


class OutcomeDigest:
    """Hash of everything a run produced, except its run ID and wall-clock times.

    Two runs with the same configuration, seed and operator commands have the same digest.
    """

    def __init__(self) -> None:
        self._hash = hashlib.sha256()

    def add(self, record: StepRecord) -> None:
        outcome = asdict(record)
        del outcome["run_id"], outcome["recorded_at_utc"]
        self._hash.update(json.dumps(outcome, sort_keys=True).encode())

    def hexdigest(self) -> str:
        return self._hash.hexdigest()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")
