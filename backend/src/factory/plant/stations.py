"""CNC machines and robots: one part at a time through a list of phases."""

from abc import abstractmethod
from collections.abc import Generator
from enum import Enum, auto
from typing import Any

import simpy
from simpy.resources.store import StoreGet, StorePut

from factory.domain import equations as eq
from factory.domain.config import Asset, FactoryConfig, FaultEffects, MachineCycle, Phase
from factory.domain.enums import ComponentType, OperatingState, PartStage, SensorKind
from factory.domain.observation import AssetTags

from .assets import PlantAsset
from .clock import PlantClock
from .parts import Part, PartLedger
from .rng import Stream, generator, jitter

Events = Generator[simpy.Event, Any, Any]
EPS = 1e-9


class Activity(Enum):
    IDLE = auto()
    WAITING_FOR_PART = auto()
    PROCESSING = auto()
    WAITING_FOR_SPACE = auto()


ACTIVITY_STATE = {
    Activity.IDLE: OperatingState.IDLE,
    Activity.WAITING_FOR_PART: OperatingState.STARVED,
    Activity.PROCESSING: OperatingState.RUNNING,
    Activity.WAITING_FOR_SPACE: OperatingState.BLOCKED,
}


class Station(PlantAsset):
    """Takes a part from `source`, works through the cycle, and puts it into its own `output`.

    Work advances by the running time integrated in each step. A stop therefore freezes the cycle
    exactly where it is, and a restart continues it.
    """

    work_stage: PartStage
    output_stage: PartStage

    def __init__(
        self,
        asset: Asset,
        config: FactoryConfig,
        clock: PlantClock,
        ledger: PartLedger,
        cycle: MachineCycle,
        source: simpy.Store,
        seed: int,
    ) -> None:
        super().__init__(asset, config, clock)
        self.cycle = cycle
        self.ledger = ledger
        self.source = source
        self.output_id = f"{asset.id}-OUT"
        self.output = simpy.Store(clock.env, capacity=cycle.output_capacity)
        self.activity = Activity.IDLE
        self.part: Part | None = None
        self.cycle_number = 0
        self.phase: Phase | None = None
        self.phase_started_at: float | None = None
        self._phase_duration = 0.0
        self._phase_remaining = 0.0
        self._load_factor = 1.0
        self._credit_s = 0.0  # running time not yet turned into work
        self._scrap_requested = False
        self._request: StoreGet | StorePut | None = None  # waiting for a part or for space
        self._rng = generator(seed, Stream.PROCESS, asset.id)
        clock.env.process(self._run())

    # --- Discrete behaviour (SimPy) ---

    def stop(self) -> None:
        super().stop()
        if self._request is not None and not self._request.triggered:
            self._request.cancel()  # nothing may enter or leave a stopped station
            self._request = None
        policy = self.config.layout.process.interrupted_part_policy
        if policy == "scrap" and self.activity is Activity.PROCESSING:
            self._scrap_requested = True

    def _run(self) -> Events:
        process = self.config.layout.process
        while True:
            part: Part = yield from self._take_part()
            self.part = part
            self.ledger.move(part, self.work_stage, self.id)
            self.activity = Activity.PROCESSING
            self.cycle_number += 1
            self._load_factor = jitter(self._rng, process.load_jitter)
            stretch = jitter(self._rng, process.cycle_time_jitter)
            for phase in self.cycle.phases:
                yield from self._work(phase, phase.duration_s * stretch)
                if self._scrap_requested:
                    break
            self.phase = None
            self.phase_started_at = None
            if self._scrap_requested:
                self._scrap_requested = False
                self.ledger.scrap(part)
            else:
                yield from self._put_part(part)
                self.parts_completed += 1
            self.part = None

    def _take_part(self) -> Events:
        while True:
            while not self.enabled:
                self.activity = Activity.IDLE
                yield self.clock.tick
            request = self._request = self.source.get()
            while self._request is request and not request.triggered:
                self.activity = Activity.WAITING_FOR_PART
                yield request | self.clock.tick
            if request.triggered:
                self._request = None
                part = yield request
                return part

    def _work(self, phase: Phase, duration: float) -> Events:
        self.phase = phase
        self.phase_started_at = self.clock.now
        self._phase_duration = self._phase_remaining = duration
        while self._phase_remaining > EPS and not self._scrap_requested:
            rate = self.speed_actual if phase.speed_scaled else 1.0
            if self._credit_s <= EPS or rate <= EPS:
                self._credit_s = 0.0
                yield self.clock.tick
                continue
            used = min(self._credit_s, self._phase_remaining / rate)
            self._credit_s -= used
            self._phase_remaining -= used * rate

    def _put_part(self, part: Part) -> Events:
        while True:
            while not self.enabled:
                yield self.clock.tick  # keep holding the part
            request = self._request = self.output.put(part)
            while self._request is request and not request.triggered:
                self.activity = Activity.WAITING_FOR_SPACE
                yield request | self.clock.tick
            if request.triggered:
                self._request = None
                self.ledger.move(part, self.output_stage, self.output_id)
                return

    # --- Continuous behaviour ---

    def _production_state(self) -> OperatingState:
        return ACTIVITY_STATE[self.activity]

    def _evolve(self, state: OperatingState, dt: float) -> None:
        running = state is OperatingState.RUNNING
        target = self.speed_setpoint if running else 0.0
        self.speed_actual = eq.first_order_lag(self.speed_actual, target, self._speed_lag_s(), dt)
        self.load = self.phase.load * self._load_factor if running and self.phase else 0.0
        self._credit_s = dt if running else 0.0
        self._evolve_physics(dt)

    @abstractmethod
    def _speed_lag_s(self) -> float: ...

    @abstractmethod
    def _evolve_physics(self, dt: float) -> None: ...

    def _coolant_boost(self) -> float | None:
        return None

    def tags(self) -> AssetTags:
        in_phase = self.phase is not None
        return AssetTags(
            asset_id=self.id,
            operating_state=self.state,
            speed_setpoint_ratio=self.speed_setpoint,
            speed_actual_ratio=self.speed_actual,
            load=self.load,
            power_w=self.power_w,
            coolant_boost=self._coolant_boost(),
            parts_completed=self.parts_completed,
            cycle_id=f"{self.id}-C{self.cycle_number:05d}" if self.part else None,
            phase=self.phase.name if self.phase else None,
            phase_started_at=self.phase_started_at,
            phase_progress=1.0 - self._phase_remaining / self._phase_duration if in_phase else None,
            energy_kwh=self.energy_kwh,
            downtime_s=self.downtime_s,
        )


class CncMachine(Station):
    work_stage = PartStage.MACHINING
    output_stage = PartStage.CNC_OUTPUT

    def __init__(
        self,
        asset: Asset,
        config: FactoryConfig,
        clock: PlantClock,
        ledger: PartLedger,
        source: simpy.Store,
        seed: int,
        warm: bool,
    ) -> None:
        cycle = config.layout.process.cnc
        super().__init__(asset, config, clock, ledger, cycle, source, seed)
        p = self.physics = config.physics.cnc
        self.coolant_boost = 1.0
        self.cooling_efficiency = 1.0
        self.bearing_wear = 0.0
        self.wear_rate = p.wear_rate_per_s
        self.temperature_c = config.physics.ambient_c
        if warm:
            self.speed_actual = 1.0
            self.temperature_c = eq.thermal_equilibrium(
                eq.cnc_heat(p, eq.cnc_power(p, cycle.mean_load, 1.0), 0.0),
                eq.cnc_cooling(p, 1.0, 1.0),
                config.physics.ambient_c,
            )

    def _speed_lag_s(self) -> float:
        return self.physics.speed_lag_s

    def _coolant_boost(self) -> float:
        return self.coolant_boost

    def _evolve_physics(self, dt: float) -> None:
        p = self.physics
        self.power_w = eq.cnc_power(p, self.load, self.speed_actual) if self.energised else 0.0
        wear_rate = eq.bearing_wear_rate(
            p, self.wear_rate, self.load, self.speed_actual, self.temperature_c
        )
        self.temperature_c = eq.thermal_step(
            self.temperature_c,
            eq.cnc_heat(p, self.power_w, self.bearing_wear),
            eq.cnc_cooling(p, self.cooling_efficiency, self.coolant_boost),
            self.config.physics.ambient_c,
            p.c_thermal_j_per_k,
            dt,
        )
        self.bearing_wear = min(p.wear_max, self.bearing_wear + wear_rate * dt)
        self.health[ComponentType.BEARING] = max(0.0, 1.0 - self.bearing_wear)
        self.health[ComponentType.COOLING_SYSTEM] = self.cooling_efficiency

    def apply_fault(self, effects: FaultEffects) -> None:
        if effects.cooling_efficiency is not None:
            self.cooling_efficiency = min(self.cooling_efficiency, effects.cooling_efficiency)
        if effects.bearing_wear_rate_per_s is not None:
            self.wear_rate = effects.bearing_wear_rate_per_s

    def repair(self, component: ComponentType) -> None:
        super().repair(component)
        if component is ComponentType.COOLING_SYSTEM:
            self.cooling_efficiency = 1.0
        elif component is ComponentType.BEARING:
            self.bearing_wear = 0.0
            self.wear_rate = self.physics.wear_rate_per_s

    def true_value(self, kind: SensorKind) -> float:
        if kind is SensorKind.TEMPERATURE:
            return self.temperature_c
        if kind is SensorKind.VIBRATION:
            return eq.vibration(self.physics, self.bearing_wear, self.speed_actual)
        raise KeyError(kind)

    def latent(self) -> dict[str, float]:
        return {
            "temperature_c": self.temperature_c,
            "cooling_efficiency": self.cooling_efficiency,
            "bearing_wear": self.bearing_wear,
            "spindle_health": self.health[ComponentType.SPINDLE],
        }


class RobotCell(Station):
    work_stage = PartStage.ASSEMBLY
    output_stage = PartStage.ROBOT_OUTPUT

    def __init__(
        self,
        asset: Asset,
        config: FactoryConfig,
        clock: PlantClock,
        ledger: PartLedger,
        source: simpy.Store,
        seed: int,
        warm: bool,
    ) -> None:
        cycle = config.layout.process.robot
        super().__init__(asset, config, clock, ledger, cycle, source, seed)
        p = self.physics = config.physics.robot
        self.current_a = 0.0
        self.temperature_c = config.physics.ambient_c
        if warm:
            mean_current = p.i_idle_a + p.i_load_a * cycle.mean_load * p.nominal_utilisation
            self.temperature_c = eq.thermal_equilibrium(
                p.k_q * p.effective_voltage_v * mean_current,
                p.k_w_per_k,
                config.physics.ambient_c,
            )

    def _speed_lag_s(self) -> float:
        return self.physics.speed_lag_s

    def _evolve_physics(self, dt: float) -> None:
        p = self.physics
        friction = self._friction(
            (ComponentType.SERVO_MOTOR, ComponentType.GEARBOX), p.friction_per_health_loss
        )
        torque = self.load * self.speed_actual
        self.current_a = (p.i_idle_a + p.i_load_a * torque) * friction if self.energised else 0.0
        self.power_w = p.effective_voltage_v * self.current_a
        self.temperature_c = eq.thermal_step(
            self.temperature_c,
            p.k_q * self.power_w,
            p.k_w_per_k,
            self.config.physics.ambient_c,
            p.c_thermal_j_per_k,
            dt,
        )

    def true_value(self, kind: SensorKind) -> float:
        if kind is SensorKind.TEMPERATURE:
            return self.temperature_c
        if kind is SensorKind.MOTOR_CURRENT:
            return self.current_a
        raise KeyError(kind)

    def latent(self) -> dict[str, float]:
        return {
            "temperature_c": self.temperature_c,
            "servo_motor_health": self.health[ComponentType.SERVO_MOTOR],
            "gearbox_health": self.health[ComponentType.GEARBOX],
        }
