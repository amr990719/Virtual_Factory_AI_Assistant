"""A scripted stand-in for the twin's CNC temperature policy (§6), for Milestone 1 tests only.

It exists so that the plant can be calibrated in closed loop before the real twin is written. It
sees only `ObservationFrame`s. It is not the twin, and passing with it says nothing about the twin.
"""

from collections.abc import Callable

from factory.domain import equations as eq
from factory.domain.commands import (
    AuthorizeRepair,
    Command,
    DispatchEngineer,
    SetCoolantBoost,
    SetSpeed,
    StartAsset,
    StopAsset,
)
from factory.domain.config import FactoryConfig
from factory.domain.enums import MaintenanceEventType
from factory.domain.observation import ObservationFrame


class Hold:
    """True once a condition has held without interruption for `seconds`."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.since: float | None = None

    def update(self, condition: bool, now: float) -> bool:
        if not condition:
            self.since = None
            return False
        if self.since is None:
            self.since = now
        return now - self.since >= self.seconds


class ScriptedCoolingPolicy:
    """Warning → 70 % speed and coolant boost; trip → stop, repair, cool down, restart."""

    def __init__(self, config: FactoryConfig, asset_id: str, engineer_id: str) -> None:
        self.config = config
        self.asset_id = asset_id
        self.engineer_id = engineer_id
        self.times: dict[str, float] = {}
        self.expected = eq.thermal_equilibrium(
            eq.cnc_heat(config.physics.cnc, eq.cnc_power(config.physics.cnc, 1.0, 1.0), 0.0),
            eq.cnc_cooling(config.physics.cnc, 1.0, 1.0),
            config.physics.ambient_c,
        )
        self._commands = 0
        self._residual = Hold(20)
        self._warning = Hold(5)
        self._trip = Hold(5)
        self._cool = Hold(15)

    def decide(self, frame: ObservationFrame) -> list[Command]:
        now = frame.simulated_time
        temp = frame.readings[f"{self.asset_id}-TEMP"].value
        assert temp is not None
        if self._residual.update(temp - self._expected_temperature(frame) > 5.0, now):
            self.times.setdefault("advisory", now)
        commands: list[Command] = []
        if self._warning.update(temp >= 85.0, now) and "warning" not in self.times:
            self.times["warning"] = now
            commands += [
                SetSpeed(self._id(), self.asset_id, 0.7),
                SetCoolantBoost(self._id(), self.asset_id, 1.2),
            ]
        if self._trip.update(temp >= 95.0, now) and "trip" not in self.times:
            self.times["trip"] = now
            commands += [
                StopAsset(self._id(), self.asset_id),
                DispatchEngineer(self._id(), "WO-1", self.engineer_id, self.asset_id),
            ]
        if "trip" in self.times and temp < 75.0:
            self.times.setdefault("below_75", now)
        for event in frame.maintenance_events:
            if event.event_type is MaintenanceEventType.INSPECTION_FINDING:
                commands.append(AuthorizeRepair(self._id(), "WO-1", event.failure_modes[0]))
            if event.event_type is MaintenanceEventType.REPAIR_COMPLETED:
                self.times["repaired"] = event.occurred_at
        cool = self._cool.update("trip" in self.times and temp < 75.0, now)
        if cool and "repaired" in self.times and "restart" not in self.times:
            self.times["restart"] = now
            commands += [
                SetSpeed(self._id(), self.asset_id, 1.0),
                SetCoolantBoost(self._id(), self.asset_id, 1.0),
                StartAsset(self._id(), self.asset_id),
            ]
        return commands

    def _expected_temperature(self, frame: ObservationFrame) -> float:
        """The thermal equation with nominal parameters, driven by observed tags."""
        p = self.config.physics.cnc
        tags = frame.tags[self.asset_id]
        assert tags.speed_actual_ratio is not None and tags.coolant_boost is not None
        energised = tags.power_w > 0
        power = eq.cnc_power(p, tags.load, tags.speed_actual_ratio) if energised else 0.0
        self.expected = eq.thermal_step(
            self.expected,
            eq.cnc_heat(p, power, 0.0),
            eq.cnc_cooling(p, 1.0, tags.coolant_boost),
            self.config.physics.ambient_c,
            p.c_thermal_j_per_k,
            self.config.physics.dt_s,
        )
        return self.expected

    def _id(self) -> str:
        self._commands += 1
        return f"cmd-{self._commands}"


class Timeline:
    """Issues prepared commands at fixed simulated times."""

    def __init__(self, entries: dict[float, list[Command]]) -> None:
        self.entries = entries

    def decide(self, frame: ObservationFrame) -> list[Command]:
        return self.entries.get(frame.simulated_time, [])


class Callback:
    def __init__(self, function: Callable[[ObservationFrame], list[Command]]) -> None:
        self.decide = function
