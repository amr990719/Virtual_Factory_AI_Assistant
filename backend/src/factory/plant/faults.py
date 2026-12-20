"""Fault injection and repair. A fault changes model parameters; the equations do the rest."""

from collections.abc import Generator
from dataclasses import dataclass
from typing import Any

import simpy

from factory.domain.config import FactoryConfig, FaultInjection
from factory.domain.enums import FailureMode

from .assets import PlantAsset
from .clock import PlantClock
from .rng import Stream, generator
from .sensors import VirtualSensor
from .stations import CncMachine
from .truth import TruthEvent, TruthSink


@dataclass(frozen=True, slots=True)
class ActiveFault:
    fault_id: str
    failure_mode: FailureMode
    asset_id: str
    sensor_id: str | None
    origin: str


class FaultManager:
    def __init__(
        self,
        config: FactoryConfig,
        clock: PlantClock,
        assets: dict[str, PlantAsset],
        sensors: dict[str, VirtualSensor],
        truth: TruthSink,
        seed: int,
    ) -> None:
        self.config = config
        self.clock = clock
        self.assets = assets
        self.sensors = sensors
        self.truth = truth
        self.active: list[ActiveFault] = []
        self._count = 0
        self._rng = generator(seed, Stream.FAILURES, "schedule")

    def schedule(self, fault: FaultInjection) -> None:
        self.config.check_fault(fault)
        self.clock.env.process(self._inject_at(fault))

    def _inject_at(self, fault: FaultInjection) -> Generator[simpy.Event, Any, None]:
        yield self.clock.env.timeout(max(0.0, fault.at_s - self.clock.now))
        self.inject(fault, "scenario")

    def inject(self, fault: FaultInjection, origin: str) -> None:
        self.config.check_fault(fault)
        effects = self.config.failures.modes[fault.failure_mode].effects
        if fault.sensor_id is not None:
            self.sensors[fault.sensor_id].fault = effects.sensor_output
        else:
            self.assets[fault.asset_id].apply_fault(effects)
        self._count += 1
        active = ActiveFault(
            f"F-{self._count:04d}", fault.failure_mode, fault.asset_id, fault.sensor_id, origin
        )
        self.active.append(active)
        self._log("FAULT_INJECTED", active)

    def run_autonomous(self) -> None:
        self.clock.env.process(self._autonomous())

    def _autonomous(self) -> Generator[simpy.Event, Any, None]:
        policy = self.config.failures.autonomous
        modes = list(policy.weights)
        total = sum(policy.weights.values())
        weights = [policy.weights[m] / total for m in modes]
        mean_extra_s = max(0.0, policy.mean_interval_s - policy.minimum_gap_s)
        while True:
            gap = policy.minimum_gap_s + float(self._rng.exponential(mean_extra_s))
            yield self.clock.env.timeout(gap)
            mode = modes[int(self._rng.choice(len(modes), p=weights))]
            types = self.config.failures.modes[mode].asset_types
            candidates = [a.id for a in self.config.layout.assets if a.type in types]
            asset_id = candidates[int(self._rng.integers(len(candidates)))]
            sensor_pick = float(self._rng.random())
            if any(f.asset_id == asset_id for f in self.active):
                continue  # one fault at a time per asset; the draws above keep the stream aligned
            sensor_id = None
            if mode is FailureMode.SENSOR_DROPOUT:
                own = [s.id for s in self.config.sensors() if s.asset_id == asset_id]
                sensor_id = own[int(sensor_pick * len(own))]
            self.inject(
                FaultInjection(
                    at_s=self.clock.now, failure_mode=mode, asset_id=asset_id, sensor_id=sensor_id
                ),
                "autonomous",
            )

    def findings(self, asset_id: str) -> tuple[FailureMode, ...]:
        """What a physical inspection of this asset reveals."""
        found = [f.failure_mode for f in self.active if f.asset_id == asset_id]
        asset = self.assets[asset_id]
        threshold = self.config.failures.wear_finding_threshold
        if isinstance(asset, CncMachine) and asset.bearing_wear >= threshold:
            found.append(FailureMode.BEARING_WEAR)
        return tuple(dict.fromkeys(found))

    def repair(self, asset_id: str, failure_mode: FailureMode) -> None:
        """Restore what this failure mode affects, and clear every fault on the same component."""
        modes = self.config.failures.modes
        component = modes[failure_mode].component
        if component is not None:
            self.assets[asset_id].repair(component)
        for fault in list(self.active):
            if fault.asset_id != asset_id or modes[fault.failure_mode].component is not component:
                continue
            if fault.sensor_id is not None:
                self.sensors[fault.sensor_id].fault = None
            self.active.remove(fault)
            self._log("FAULT_REPAIRED", fault)

    def _log(self, event_type: str, fault: ActiveFault) -> None:
        self.truth.event(
            TruthEvent(
                self.clock.now,
                event_type,
                fault.fault_id,
                fault.failure_mode,
                fault.asset_id,
                fault.sensor_id,
                fault.origin,
            )
        )
