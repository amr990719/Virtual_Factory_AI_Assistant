"""Expected behaviour: the machine equations with nominal parameters, driven by observed tags."""

from typing import Protocol

from factory.domain import equations as eq
from factory.domain.config import CncPhysics, ConveyorPhysics, RobotPhysics
from factory.domain.enums import OperatingState
from factory.domain.observation import AssetTags

DOWN = (OperatingState.STOPPED, OperatingState.MAINTENANCE)


class ExpectedModel(Protocol):
    value: float | None

    def step(self, tags: AssetTags, dt_s: float) -> None: ...


class ExpectedCncTemperature:
    """A healthy CNC: full cooling efficiency and an unworn bearing."""

    def __init__(self, physics: CncPhysics, ambient_c: float) -> None:
        self.physics = physics
        self.ambient_c = ambient_c
        self.value: float | None = None

    def step(self, tags: AssetTags, dt_s: float) -> None:
        if self.value is None:
            return
        p = self.physics
        down = tags.operating_state in DOWN
        power = 0.0 if down else eq.cnc_power(p, tags.load, tags.speed_actual_ratio or 0.0)
        cooling = eq.cnc_cooling(p, 1.0, tags.coolant_boost or 1.0)
        self.value = eq.thermal_step(
            self.value,
            eq.cnc_heat(p, power, 0.0),
            cooling,
            self.ambient_c,
            p.c_thermal_j_per_k,
            dt_s,
        )


class ExpectedRobotTemperature:
    """A robot with nominal friction. It doesn't use the power tag: see ADR 0001."""

    def __init__(self, physics: RobotPhysics, ambient_c: float) -> None:
        self.physics = physics
        self.ambient_c = ambient_c
        self.value: float | None = None

    def step(self, tags: AssetTags, dt_s: float) -> None:
        if self.value is None:
            return
        p = self.physics
        torque = tags.load * (tags.speed_actual_ratio or 0.0)
        current = 0.0 if tags.operating_state in DOWN else p.i_idle_a + p.i_load_a * torque
        heat = p.k_q * p.effective_voltage_v * current
        self.value = eq.thermal_step(
            self.value, heat, p.k_w_per_k, self.ambient_c, p.c_thermal_j_per_k, dt_s
        )


class ExpectedConveyorCurrent:
    """Motor current for the number of parts on the belt, with nominal friction."""

    def __init__(self, physics: ConveyorPhysics) -> None:
        self.physics = physics
        self.value: float | None = None

    def step(self, tags: AssetTags, dt_s: float) -> None:
        p = self.physics
        down = tags.operating_state in DOWN
        self.value = 0.0 if down else p.i_idle_a + p.i_load_a * tags.load
