"""Accumulating conveyor: parts ride the belt and queue behind each other at the end."""

from collections.abc import Generator
from dataclasses import dataclass
from typing import Any

import simpy

from factory.domain import equations as eq
from factory.domain.config import Asset, FactoryConfig, FaultEffects
from factory.domain.enums import ComponentType, OperatingState, PartStage, SensorKind
from factory.domain.observation import AssetTags

from .assets import PlantAsset
from .clock import PlantClock
from .parts import Part, PartLedger
from .stations import Station

Events = Generator[simpy.Event, Any, Any]


@dataclass(slots=True)
class BeltItem:
    part: Part
    position_m: float


class Conveyor(PlantAsset):
    """Parts enter only while the belt moves and the infeed is clear.

    They leave only while it moves and the downstream buffer has room. Otherwise they accumulate,
    which is the backpressure.
    """

    def __init__(
        self,
        asset: Asset,
        config: FactoryConfig,
        clock: PlantClock,
        ledger: PartLedger,
        stage: PartStage,
        feeders: dict[str, Station],
        downstream: simpy.Store | None,
        warm: bool,
    ) -> None:
        super().__init__(asset, config, clock)
        self.layout = config.layout.conveyors[asset.id]
        self.physics = config.physics.conveyor
        self.ledger = ledger
        self.stage = stage
        self.downstream = downstream  # None: finished goods, which has no limit
        self.belt: list[BeltItem] = []  # head (furthest along) first
        self.current_a = 0.0
        self.speed_factor = 1.0
        self.fault_friction = 1.0
        self.speed_actual = 1.0 if warm else 0.0
        self.feeders = [feeders[infeed.from_asset] for infeed in self.layout.infeeds]
        for infeed in self.layout.infeeds:
            clock.env.process(self._feed(feeders[infeed.from_asset], infeed.at_m))
        clock.env.process(self._discharge())

    @property
    def belt_speed_m_s(self) -> float:
        return self.speed_actual * self.layout.nominal_speed_m_s

    # --- Discrete behaviour (SimPy) ---

    def _moving(self) -> bool:
        return self.energised and self.speed_actual >= self.physics.min_transfer_speed_ratio

    def _clear_at(self, position_m: float) -> bool:
        gap = self.layout.part_spacing_m - 1e-9
        return all(abs(item.position_m - position_m) >= gap for item in self.belt)

    def _feed(self, station: Station, at_m: float) -> Events:
        while True:
            yield self.clock.tick
            if self._moving() and station.output.items and self._clear_at(at_m):
                part: Part = yield station.output.get()
                self.ledger.move(part, self.stage, self.id)
                index = sum(item.position_m > at_m for item in self.belt)
                self.belt.insert(index, BeltItem(part, at_m))

    def _discharge(self) -> Events:
        while True:
            yield self.clock.tick
            if not (self._moving() and self._head_at_end()):
                continue
            part = self.belt[0].part
            if self.downstream is None:
                self.belt.pop(0)
                self.ledger.finish(part, self.layout.discharge_to, self.clock.now)
            elif len(self.downstream.items) < self.downstream.capacity:
                self.belt.pop(0)
                self.ledger.move(part, PartStage.ASSEMBLY_BUFFER, self.layout.discharge_to)
                yield self.downstream.put(part)
            else:
                continue
            self.parts_completed += 1

    def _head_at_end(self) -> bool:
        return bool(self.belt) and self.belt[0].position_m >= self.layout.length_m - 1e-9

    # --- Continuous behaviour ---

    def _production_state(self) -> OperatingState:
        if not self.belt:
            waiting = any(f.output.items for f in self.feeders)
            return OperatingState.RUNNING if waiting else OperatingState.STARVED
        store = self.downstream
        if self._head_at_end() and store is not None and len(store.items) >= store.capacity:
            return OperatingState.BLOCKED
        return OperatingState.RUNNING

    def _evolve(self, state: OperatingState, dt: float) -> None:
        p = self.physics
        target = self.speed_setpoint * self.speed_factor if self.energised else 0.0
        self.speed_actual = eq.first_order_lag(self.speed_actual, target, p.speed_lag_s, dt)
        self.load = len(self.belt) / self.layout.capacity if self.energised else 0.0
        friction = self.fault_friction * self._friction(
            (ComponentType.DRIVE_MOTOR, ComponentType.BELT), p.friction_per_health_loss
        )
        torque = p.i_idle_a + p.i_load_a * self.load
        self.current_a = torque * friction if self.energised else 0.0
        self.power_w = p.effective_voltage_v * self.current_a
        self._move_parts(self.belt_speed_m_s * dt)

    def _move_parts(self, distance_m: float) -> None:
        limit = self.layout.length_m
        for item in self.belt:
            item.position_m = max(item.position_m, min(item.position_m + distance_m, limit))
            limit = item.position_m - self.layout.part_spacing_m

    def apply_fault(self, effects: FaultEffects) -> None:
        if effects.belt_speed_factor is not None:
            self.speed_factor = effects.belt_speed_factor
        if effects.belt_friction_factor is not None:
            self.fault_friction = effects.belt_friction_factor

    def repair(self, component: ComponentType) -> None:
        super().repair(component)
        if component is ComponentType.BELT:
            self.speed_factor = 1.0
            self.fault_friction = 1.0

    def true_value(self, kind: SensorKind) -> float:
        if kind is SensorKind.BELT_SPEED:
            return self.belt_speed_m_s
        if kind is SensorKind.MOTOR_CURRENT:
            return self.current_a
        raise KeyError(kind)

    def tags(self) -> AssetTags:
        return AssetTags(
            asset_id=self.id,
            operating_state=self.state,
            speed_setpoint_ratio=self.speed_setpoint,
            speed_actual_ratio=None,
            load=self.load,
            power_w=self.power_w,
            coolant_boost=None,
            parts_completed=self.parts_completed,
            cycle_id=None,
            phase=None,
            phase_started_at=None,
            phase_progress=None,
            energy_kwh=self.energy_kwh,
            downtime_s=self.downtime_s,
        )

    def latent(self) -> dict[str, float]:
        return {
            "belt_speed_m_s": self.belt_speed_m_s,
            "belt_speed_factor": self.speed_factor,
            "belt_friction_factor": self.fault_friction,
            "drive_motor_health": self.health[ComponentType.DRIVE_MOTOR],
            "belt_health": self.health[ComponentType.BELT],
        }
