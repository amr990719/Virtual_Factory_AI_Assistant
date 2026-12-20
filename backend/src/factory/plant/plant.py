"""The plant: assembles the factory, applies commands, and steps it."""

from collections.abc import Generator, Sequence
from typing import Any

import simpy

from factory.domain.commands import (
    AssetCommand,
    AuthorizeRepair,
    Command,
    DispatchEngineer,
    ReleaseEngineer,
    SetCoolantBoost,
    SetSpeed,
    StartAsset,
    StopAsset,
)
from factory.domain.config import FactoryConfig, FaultInjection, Scenario
from factory.domain.enums import AckStatus, AssetType, PartStage
from factory.domain.observation import (
    BufferLevel,
    CommandAck,
    FloorSnapshot,
    MaintenanceEvent,
    ObservationFrame,
    PartView,
    ProductionCounters,
)

from .assets import PlantAsset
from .clock import PlantClock
from .conveyor import Conveyor
from .engineers import MaintenanceCrew
from .faults import FaultManager
from .parts import Part, PartLedger
from .rng import Stream, generator
from .sensors import VirtualSensor
from .stations import CncMachine, RobotCell, Station
from .truth import NullTruthLog, TruthSample, TruthSink

RAW_BUFFER = "RAW-BUFFER"
ASSEMBLY_BUFFER = "ASSEMBLY-BUFFER"


class Plant:
    """One factory run. Deterministic for a given configuration, scenario, seed and commands."""

    def __init__(
        self,
        config: FactoryConfig,
        scenario: Scenario,
        seed: int | None = None,
        truth: TruthSink | None = None,
    ) -> None:
        self.config = config
        self.seed = scenario.seed if seed is None else seed
        self.truth: TruthSink = truth if truth is not None else NullTruthLog()
        self.clock = PlantClock(config.physics.dt_s)
        self.ledger = PartLedger()
        self._acks: list[CommandAck] = []
        self._maintenance_events: list[MaintenanceEvent] = []

        process = config.layout.process
        env = self.clock.env
        self.raw_buffer = simpy.Store(env, capacity=process.raw.capacity)
        self.assembly_buffer = simpy.Store(env, capacity=process.assembly_buffer_capacity)
        for _ in range(process.raw.initial_stock):
            self.raw_buffer.put(self._new_raw_part())

        warm = scenario.initial_condition == "warm"
        self.stations: dict[str, Station] = {}
        for asset in config.layout.assets:
            if asset.type is AssetType.CNC:
                self.stations[asset.id] = CncMachine(
                    asset, config, self.clock, self.ledger, self.raw_buffer, self.seed, warm
                )
            elif asset.type is AssetType.ROBOT:
                self.stations[asset.id] = RobotCell(
                    asset, config, self.clock, self.ledger, self.assembly_buffer, self.seed, warm
                )
        self.conveyors = {
            asset.id: self._build_conveyor(asset.id, warm)
            for asset in config.layout.assets
            if asset.type is AssetType.CONVEYOR
        }
        everything: dict[str, PlantAsset] = {**self.stations, **self.conveyors}
        self.assets = {a.id: everything[a.id] for a in config.layout.assets}
        self.sensors = {s.id: VirtualSensor(s, self.seed) for s in config.sensors()}
        self.faults = FaultManager(
            config, self.clock, self.assets, self.sensors, self.truth, self.seed
        )
        self.crew = MaintenanceCrew(
            config,
            self.clock,
            self.assets,
            self.faults,
            self._maintenance_events.append,
            self.seed,
        )
        for fault in scenario.faults:
            self.faults.schedule(fault)
        if scenario.autonomous_failures:
            self.faults.run_autonomous()
        env.process(self._supply_raw_parts())
        self.clock.settle()

    # --- Construction ---

    def _build_conveyor(self, asset_id: str, warm: bool) -> Conveyor:
        to_assembly = self.config.layout.conveyors[asset_id].discharge_to == ASSEMBLY_BUFFER
        return Conveyor(
            self.config.asset(asset_id),
            self.config,
            self.clock,
            self.ledger,
            PartStage.TRANSFER if to_assembly else PartStage.OUTBOUND,
            self.stations,
            self.assembly_buffer if to_assembly else None,
            warm,
        )

    def _new_raw_part(self) -> Part:
        return self.ledger.create(self.clock.now, PartStage.RAW_BUFFER, RAW_BUFFER)

    def _supply_raw_parts(self) -> Generator[simpy.Event, Any, None]:
        raw = self.config.layout.process.raw
        rng = generator(self.seed, Stream.PROCESS, "raw-supply")
        while True:
            spread = raw.arrival_jitter * float(rng.uniform(-1.0, 1.0))
            yield self.clock.env.timeout(raw.arrival_interval_s * (1.0 + spread))
            while len(self.raw_buffer.items) >= raw.capacity:
                yield self.clock.tick  # the supplier waits at the gate; no part exists yet
            yield self.raw_buffer.put(self._new_raw_part())

    # --- Stepping ---

    def step(self, commands: Sequence[Command] = ()) -> ObservationFrame:
        """Apply commands, evolve one integration step, then sample the sensors."""
        for command in commands:
            reason = self._apply(command)
            status = AckStatus.APPLIED if reason is None else AckStatus.REJECTED
            self._acks.append(CommandAck(command.command_id, status, self.clock.now, reason))
        self.clock.settle()
        self.clock.advance(self._integrate)
        self._log_truth()
        return self._observe()

    def inject_fault(self, fault: FaultInjection) -> None:
        """Demo control, applied immediately. The twin gets no notice of it."""
        self.faults.inject(fault, "manual")

    def _integrate(self, dt: float) -> None:
        for asset in self.assets.values():
            asset.integrate(dt)

    def _apply(self, command: Command) -> str | None:
        """Returns a rejection reason, or None when the command was applied."""
        match command:
            case DispatchEngineer():
                if command.asset_id not in self.assets:
                    return f"unknown asset {command.asset_id}"
                return self.crew.dispatch(
                    command.work_order_id, command.engineer_id, command.asset_id
                )
            case AuthorizeRepair():
                return self.crew.authorize_repair(command.work_order_id, command.failure_mode)
            case ReleaseEngineer():
                return self.crew.release(command.work_order_id)
            case _:
                return self._apply_to_asset(command)

    def _apply_to_asset(self, command: AssetCommand) -> str | None:
        asset = self.assets.get(command.asset_id)
        if asset is None:
            return f"unknown asset {command.asset_id}"
        physics = self.config.physics
        match command:
            case SetSpeed():
                low, high = physics.speed_ratio_min, physics.speed_ratio_max
                if not low <= command.speed_ratio <= high:
                    return f"speed ratio must be between {low} and {high}"
                asset.speed_setpoint = command.speed_ratio
            case SetCoolantBoost():
                if not isinstance(asset, CncMachine):
                    return f"{asset.id} has no coolant system"
                if command.boost not in physics.cnc.coolant_boost_levels:
                    return f"unsupported coolant boost {command.boost}"
                asset.coolant_boost = command.boost
            case StopAsset():
                asset.stop()
            case StartAsset():
                if asset.locked_out:
                    return f"{asset.id} is locked out for maintenance"
                asset.start()
        return None

    # --- Outputs ---

    def _log_truth(self) -> None:
        latent = {asset_id: asset.latent() for asset_id, asset in self.assets.items()}
        self.truth.sample(TruthSample(self.clock.sequence, self.clock.now, latent))

    def _observe(self) -> ObservationFrame:
        now = self.clock.now
        frame = ObservationFrame(
            sequence=self.clock.sequence,
            simulated_time=now,
            readings={
                s.id: s.sample(self.assets[s.asset_id].true_value(s.spec.kind), now)
                for s in self.sensors.values()
            },
            tags={asset_id: asset.tags() for asset_id, asset in self.assets.items()},
            buffers={
                buffer_id: BufferLevel(buffer_id, len(store.items), int(store.capacity))
                for buffer_id, store in self._buffers().items()
            },
            engineers={e: self.crew.status(e) for e in self.crew.people},
            production=ProductionCounters(
                parts_created=self.ledger.created,
                parts_finished=self.ledger.finished,
                parts_scrapped=self.ledger.scrapped,
                work_in_progress=len(self.ledger.active),
                throughput_per_hour=self.ledger.throughput_per_hour(now),
                energy_kwh=sum(a.energy_kwh for a in self.assets.values()),
            ),
            acks=tuple(self._acks),
            maintenance_events=tuple(self._maintenance_events),
        )
        self._acks.clear()
        self._maintenance_events.clear()
        return frame

    def _buffers(self) -> dict[str, simpy.Store]:
        outputs = {s.output_id: s.output for s in self.stations.values()}
        return {RAW_BUFFER: self.raw_buffer, ASSEMBLY_BUFFER: self.assembly_buffer, **outputs}

    def floor(self) -> FloorSnapshot:
        """Where every part physically is, read from the containers rather than the ledger."""
        parts: list[PartView] = []
        for buffer_id, store in self._buffers().items():
            parts.extend(
                PartView(p.part_id, p.stage, buffer_id, None, slot)
                for slot, p in enumerate(store.items)
            )
        for station in self.stations.values():
            if station.part is not None:
                part = station.part
                parts.append(PartView(part.part_id, part.stage, station.id, None, None))
        for conveyor in self.conveyors.values():
            parts.extend(
                PartView(i.part.part_id, i.part.stage, conveyor.id, i.position_m, None)
                for i in conveyor.belt
            )
        return FloorSnapshot(self.clock.sequence, self.clock.now, tuple(parts))
