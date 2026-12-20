"""Drives the twin alone with hand-made frames, so that rules can be tested with exact values."""

from dataclasses import replace

from factory.domain.commands import Command, SetCoolantBoost, SetSpeed, StartAsset, StopAsset
from factory.domain.config import FactoryConfig
from factory.domain.enums import AckStatus, EngineerPhase, OperatingState, Quality
from factory.domain.events import FactoryEvent, Payload, TwinSnapshot
from factory.domain.knowledge import TwinKnowledge
from factory.domain.observation import CommandAck, MaintenanceEvent, ObservationFrame
from factory.plant.plant import Plant
from factory.twin.twin import DigitalTwin


class TwinBench:
    """Every asset runs nominally, with constant readings, until a test changes them.

    Commands are acknowledged as applied on the next frame, and change the tags accordingly.
    """

    def __init__(self, config: FactoryConfig, early_inspection: bool = False) -> None:
        self.twin = DigitalTwin(TwinKnowledge.from_config(config, early_inspection))
        template = Plant(config, config.scenarios["nominal_baseline"]).step()
        self.template = template
        self.readings: dict[str, float | None] = {}
        self.override: dict[str, tuple[Quality, float | None]] = {}  # None: sampled now
        for sensor_id in template.readings:
            asset_id, _, kind = sensor_id.rpartition("-")
            nominal = {"VIB": 2.0, "SPEED": 0.6}.get(kind)
            if kind == "TEMP":
                nominal = 65.0 if asset_id.startswith("CNC") else 50.0
            if kind == "CURRENT":
                nominal = 1.8 if asset_id.startswith("CONV") else 3.0
            self.readings[sensor_id] = nominal
        # Load 1.0 at full speed keeps the expected CNC temperature at 65 °C.
        self.tags = {
            asset_id: replace(
                tags,
                operating_state=OperatingState.RUNNING,
                load={"C": 1.0, "R": 0.55}[asset_id[0]] if not asset_id.startswith("CONV") else 0.0,
                speed_actual_ratio=None if asset_id.startswith("CONV") else 1.0,
            )
            for asset_id, tags in template.tags.items()
        }
        self.engineers = dict(template.engineers)
        self.maintenance: list[MaintenanceEvent] = []
        self.reject: dict[type, str] = {}
        self.time = 0
        self.unacknowledged: tuple[Command, ...] = ()
        self.commands: list[tuple[int, Command]] = []
        self.events: list[FactoryEvent] = []
        self.snapshot: TwinSnapshot | None = None

    def step(self, seconds: int = 1, *operator: Command) -> TwinSnapshot:
        for _ in range(seconds):
            acks = []
            for command in (*operator, *self.unacknowledged):
                reason = self.reject.get(type(command))
                status = AckStatus.APPLIED if reason is None else AckStatus.REJECTED
                acks.append(CommandAck(command.command_id, status, float(self.time), reason))
                if reason is None:
                    self._apply(command)
            operator = ()
            self.time += 1
            now = float(self.time)
            frame = self._frame(now, tuple(acks))
            output = self.twin.observe(frame)
            self.maintenance = []
            self.unacknowledged = output.commands
            self.commands += [(self.time, c) for c in output.commands]
            self.events += output.events
            self.snapshot = output.snapshot
        assert self.snapshot is not None
        return self.snapshot

    def _frame(self, now: float, acks: tuple[CommandAck, ...]) -> ObservationFrame:
        readings = {
            sensor_id: replace(
                self.template.readings[sensor_id],
                value=value,
                quality=Quality.MISSING if value is None else Quality.GOOD,
                sampled_at=None if value is None else now,
            )
            for sensor_id, value in self.readings.items()
        }
        for sensor_id, (quality, sampled_at) in self.override.items():
            readings[sensor_id] = replace(
                readings[sensor_id],
                quality=quality,
                sampled_at=now if sampled_at is None else sampled_at,
            )
        return replace(
            self.template,
            sequence=self.time,
            simulated_time=now,
            readings=readings,
            tags=self.tags,
            engineers=self.engineers,
            acks=acks,
            maintenance_events=tuple(self.maintenance),
        )

    def _apply(self, command: Command) -> None:
        match command:
            case StopAsset(asset_id=asset_id):
                self.set_state(asset_id, OperatingState.STOPPED)
            case StartAsset(asset_id=asset_id):
                self.set_state(asset_id, OperatingState.RUNNING)
            case SetSpeed(asset_id=asset_id, speed_ratio=ratio):
                self.tags = {
                    **self.tags,
                    asset_id: replace(self.tags[asset_id], speed_setpoint_ratio=ratio),
                }
            case SetCoolantBoost(asset_id=asset_id, boost=boost):
                self.tags = {
                    **self.tags,
                    asset_id: replace(self.tags[asset_id], coolant_boost=boost),
                }
            case _:
                pass

    def set_state(self, asset_id: str, state: OperatingState) -> None:
        self.tags = {**self.tags, asset_id: replace(self.tags[asset_id], operating_state=state)}

    def set_engineer(
        self, engineer_id: str, phase: EngineerPhase, asset_id: str | None = None
    ) -> None:
        status = replace(self.engineers[engineer_id], phase=phase, asset_id=asset_id)
        self.engineers = {**self.engineers, engineer_id: status}

    def sent(self, kind: type, asset_id: str | None = None) -> list[int]:
        """When the twin sent commands of this kind."""
        return [
            t
            for t, c in self.commands
            if isinstance(c, kind)
            and (asset_id is None or getattr(c, "asset_id", None) == asset_id)
        ]

    def payloads[P: Payload](self, kind: type[P]) -> list[P]:
        return [e.payload for e in self.events if isinstance(e.payload, kind)]
