"""The simulation session: one run, one clock, one owner of all runtime state."""

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from factory.domain.commands import AssetCommand, Command, CommandOrigin, CommandRecord
from factory.domain.config import FactoryConfig, FaultInjection
from factory.domain.enums import AckStatus
from factory.domain.events import FactoryEvent, TwinSnapshot
from factory.domain.knowledge import TwinKnowledge
from factory.domain.observation import FloorSnapshot, ObservationFrame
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
class StepRecord:
    run_id: str
    recorded_at_utc: str
    frame: ObservationFrame
    twin: TwinSnapshot | None
    events: tuple[FactoryEvent, ...]
    commands: tuple[CommandRecord, ...]  # every command decided on in this step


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
        self.config = config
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
        self._fault_queue: list[tuple[str, FaultInjection]] = []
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

    def submit_fault(self, command_id: str, fault: FaultInjection) -> None:
        """Queue a demo fault. Raises ValueError if it makes no sense for that asset."""
        self.config.check_fault(fault)
        self._fault_queue.append((command_id, fault))

    @property
    def queued_commands(self) -> tuple[CommandRecord, ...]:
        """Submitted but not decided on, as they would be recorded if the run ended now."""
        reason = "the run ended first"
        operator = [
            _command_record(c, CommandOrigin.OPERATOR, AckStatus.REJECTED, reason)
            for c in self._operator_queue
        ]
        faults = [_fault_record(i, f, AckStatus.REJECTED, reason) for i, f in self._fault_queue]
        return (*operator, *faults)

    def floor(self) -> FloorSnapshot:
        """Where every part is now."""
        return self.plant.floor()

    def step(self) -> StepRecord:
        records = []
        for command_id, fault in self._fault_queue:
            self.plant.inject_fault(fault)
            records.append(_fault_record(command_id, fault, AckStatus.APPLIED, None))

        accepted = []
        for command in self._operator_queue:
            reason = self.twin.screen(command) if self.twin is not None else None
            if reason is None:
                accepted.append(command)
            else:
                records.append(
                    _command_record(command, CommandOrigin.OPERATOR, AckStatus.REJECTED, reason)
                )
        # The twin has already decided on its own commands, and screened the operator's with
        # those decisions in mind. So the operator's come last, and a stop always holds.
        twins = self._twin_queue
        frame = self.plant.step([*twins, *accepted])
        origins = [CommandOrigin.TWIN] * len(twins) + [CommandOrigin.OPERATOR] * len(accepted)
        for sent, origin, ack in zip([*twins, *accepted], origins, frame.acks, strict=True):
            records.append(_command_record(sent, origin, ack.status, ack.reason))

        events: tuple[FactoryEvent, ...] = ()
        snapshot = None
        if self.twin is not None:
            output = self.twin.observe(frame)
            self._twin_queue = output.commands
            events, snapshot = output.events, output.snapshot
        # Only now: if the step fails, they count as never decided.
        self._operator_queue, self._fault_queue = [], []
        return StepRecord(self.run.run_id, _utc_now(), frame, snapshot, events, tuple(records))


def _command_record(
    command: Command, origin: CommandOrigin, status: AckStatus, reason: str | None
) -> CommandRecord:
    parameters = asdict(command)
    command_id = parameters.pop("command_id")
    asset_id = parameters.pop("asset_id", None)
    action = type(command).__name__
    return CommandRecord(command_id, origin, action, asset_id, parameters, status, reason)


def _fault_record(
    command_id: str, fault: FaultInjection, status: AckStatus, reason: str | None
) -> CommandRecord:
    return CommandRecord(
        command_id,
        CommandOrigin.DEMO,
        "InjectFault",
        fault.asset_id,
        {"failure_mode": fault.failure_mode, "sensor_id": fault.sensor_id},
        status,
        reason,
    )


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
