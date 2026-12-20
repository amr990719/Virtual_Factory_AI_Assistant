"""Validated configuration. Every YAML key is checked; unknown keys are errors."""

import hashlib
import json
import math
from itertools import pairwise
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, PositiveInt, model_validator

from .enums import COMPONENTS, AssetType, ComponentType, FailureMode, SensorKind

EXPECTED_ASSETS = {AssetType.CNC: 5, AssetType.ROBOT: 3, AssetType.CONVEYOR: 2}
EXPECTED_SENSORS = 20


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Point(Model):
    x: float
    y: float

    def distance_to(self, other: "Point") -> float:
        return math.hypot(self.x - other.x, self.y - other.y)


class Triangular(Model):
    low: PositiveFloat
    mode: PositiveFloat
    high: PositiveFloat

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.low <= self.mode <= self.high or self.low == self.high:
            raise ValueError("need low <= mode <= high and low < high")
        return self


# --- Layout and process (factory.yaml) ---------------------------------------------------------


class Area(Model):
    id: str
    name: str
    centre: Point
    width: PositiveFloat
    depth: PositiveFloat


class Asset(Model):
    id: str
    type: AssetType
    area: str
    position: Point
    heading_deg: float = 0.0
    service_point: Point  # where an engineer stands to work on it
    service_route: tuple[Point, ...] = ()  # extra waypoints between the aisle and that spot


class Infeed(Model):
    from_asset: str
    at_m: float = Field(ge=0)


class ConveyorLayout(Model):
    start: Point
    end: Point
    nominal_speed_m_s: PositiveFloat
    part_spacing_m: PositiveFloat
    infeeds: tuple[Infeed, ...]
    discharge_to: Literal["ASSEMBLY-BUFFER", "FINISHED-GOODS"]

    @property
    def length_m(self) -> float:
        return self.start.distance_to(self.end)

    @property
    def capacity(self) -> int:
        return math.floor(self.length_m / self.part_spacing_m + 1e-9) + 1


class Phase(Model):
    name: str
    duration_s: PositiveFloat
    load: float = Field(ge=0, le=1.5)
    speed_scaled: bool  # whether derating the machine stretches this phase


class MachineCycle(Model):
    phases: tuple[Phase, ...] = Field(min_length=1)
    output_capacity: PositiveInt

    @property
    def nominal_cycle_s(self) -> float:
        return sum(p.duration_s for p in self.phases)

    @property
    def mean_load(self) -> float:
        return sum(p.duration_s * p.load for p in self.phases) / self.nominal_cycle_s


class RawSupply(Model):
    arrival_interval_s: PositiveFloat
    arrival_jitter: float = Field(ge=0, lt=1)
    capacity: PositiveInt
    initial_stock: int = Field(ge=0)

    @model_validator(mode="after")
    def _stock_fits(self) -> Self:
        if self.initial_stock > self.capacity:
            raise ValueError("initial_stock exceeds the raw buffer capacity")
        return self


class Process(Model):
    raw: RawSupply
    assembly_buffer_capacity: PositiveInt
    cnc: MachineCycle
    robot: MachineCycle
    cycle_time_jitter: float = Field(ge=0, lt=0.5)
    load_jitter: float = Field(ge=0, lt=0.5)
    interrupted_part_policy: Literal["resume", "scrap"]


class Engineer(Model):
    id: str
    name: str
    skills: tuple[str, ...] = Field(min_length=1)
    responsible_for: tuple[str, ...]
    home: Point


class FactoryLayout(Model):
    id: str
    name: str
    aisle_y: float  # engineers walk along this line between their room and the assets
    walking_speed_m_s: PositiveFloat
    areas: tuple[Area, ...]
    assets: tuple[Asset, ...]
    conveyors: dict[str, ConveyorLayout]
    engineers: tuple[Engineer, ...]
    process: Process


# --- Physics (physics.yaml) --------------------------------------------------------------------


class CncPhysics(Model):
    c_thermal_j_per_k: PositiveFloat
    k_forced_w_per_k: PositiveFloat
    k_natural_w_per_k: PositiveFloat
    k_q: PositiveFloat
    c_wear: float = Field(ge=0)
    p_idle_w: PositiveFloat
    p_load_w: PositiveFloat
    speed_lag_s: PositiveFloat
    vibration_base: PositiveFloat
    vibration_speed: PositiveFloat
    vibration_wear: PositiveFloat
    wear_reference_temp_c: float
    wear_rate_per_s: PositiveFloat
    wear_max: PositiveFloat
    coolant_boost_levels: tuple[float, ...]


class DrivePhysics(Model):
    """Electrical drive: I = (I_idle + I_load · load) · friction and P = V · I."""

    i_idle_a: PositiveFloat
    i_load_a: PositiveFloat
    effective_voltage_v: PositiveFloat
    friction_per_health_loss: float = Field(ge=0)
    speed_lag_s: PositiveFloat


class RobotPhysics(DrivePhysics):
    c_thermal_j_per_k: PositiveFloat
    k_w_per_k: PositiveFloat
    k_q: float = Field(gt=0, le=1)
    nominal_utilisation: float = Field(gt=0, le=1)  # only used for the warm start


class ConveyorPhysics(DrivePhysics):
    min_transfer_speed_ratio: float = Field(gt=0, lt=1)


class SensorSpec(Model):
    kind: SensorKind
    suffix: str
    unit: str
    noise_sd: float = Field(ge=0)
    bias_sd: float = Field(ge=0)


class Physics(Model):
    dt_s: PositiveFloat
    ambient_c: float
    speed_ratio_min: PositiveFloat
    speed_ratio_max: PositiveFloat
    cnc: CncPhysics
    robot: RobotPhysics
    conveyor: ConveyorPhysics
    component_wear_per_hour: dict[ComponentType, float]
    sensors: dict[AssetType, tuple[SensorSpec, ...]]

    @model_validator(mode="after")
    def _numerically_stable(self) -> Self:
        # Explicit Euler oscillates above dt · k / C = 1. Stay well inside that.
        k_max = self.cnc.k_natural_w_per_k + self.cnc.k_forced_w_per_k * max(
            self.cnc.coolant_boost_levels
        )
        for name, k, c in (
            ("cnc", k_max, self.cnc.c_thermal_j_per_k),
            ("robot", self.robot.k_w_per_k, self.robot.c_thermal_j_per_k),
        ):
            if self.dt_s * k / c > 0.2:
                raise ValueError(f"{name} thermal model: dt · k / C must not exceed 0.2")
        if not self.speed_ratio_min < 1.0 <= self.speed_ratio_max:
            raise ValueError("the speed range must include 1.0")
        return self


# --- Failure catalogue (failure_modes.yaml) ----------------------------------------------------


class FaultEffects(Model):
    """Model parameters a fault changes. It can never set a temperature or a status."""

    cooling_efficiency: float | None = Field(default=None, ge=0, le=1)
    bearing_wear_rate_per_s: float | None = Field(default=None, gt=0)
    belt_speed_factor: float | None = Field(default=None, gt=0, le=1)
    belt_friction_factor: float | None = Field(default=None, ge=1)
    sensor_output: Literal["missing", "stale"] | None = None


# Which effects each asset type understands. A fault without a component is in a sensor.
EFFECTS: dict[AssetType, set[str]] = {
    AssetType.CNC: {"cooling_efficiency", "bearing_wear_rate_per_s"},
    AssetType.ROBOT: set(),
    AssetType.CONVEYOR: {"belt_speed_factor", "belt_friction_factor"},
}
SENSOR_EFFECTS = {"sensor_output"}


class FailureModeSpec(Model):
    asset_types: tuple[AssetType, ...]
    component: ComponentType | None  # None: the fault is in the installed sensor itself
    effects: FaultEffects
    symptoms: tuple[str, ...]
    required_skill: str
    inspection_time_s: Triangular
    repair_time_s: Triangular


class AutonomousFailures(Model):
    mean_interval_s: PositiveFloat
    minimum_gap_s: PositiveFloat
    weights: dict[FailureMode, PositiveFloat]


class FailureCatalogue(Model):
    modes: dict[FailureMode, FailureModeSpec]
    inspection_without_fault_s: Triangular
    wear_finding_threshold: PositiveFloat
    autonomous: AutonomousFailures


# --- Twin policy (twin.yaml) -------------------------------------------------------------------


class ResidualRule(Model):
    kind: SensorKind
    threshold: PositiveFloat
    hold_s: float = Field(ge=0)
    clear: PositiveFloat
    clear_hold_s: float = Field(ge=0)
    suspected: FailureMode | None
    message: str

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.clear >= self.threshold:
            raise ValueError("a residual must clear below its threshold")
        return self


class LimitRule(Model):
    kind: SensorKind
    warning: float
    warning_hold_s: float = Field(ge=0)
    clear: float
    clear_hold_s: float = Field(ge=0)
    critical: float
    critical_hold_s: float = Field(ge=0)
    restart_below: float
    restart_hold_s: float = Field(ge=0)
    suspected_at_warning: FailureMode | None = None
    suspected_at_critical: FailureMode | None = None
    suspect_needs_residual: bool = False

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.restart_below <= self.clear < self.warning < self.critical:
            raise ValueError("need restart_below <= clear < warning < critical")
        return self


class JamRule(Model):
    speed_below_ratio: float = Field(gt=0, lt=1)
    current_above_ratio: float = Field(gt=1)
    hold_s: float = Field(ge=0)
    clear_hold_s: float = Field(ge=0)


class SignalLossRule(Model):
    max_age_s: PositiveFloat
    raise_after_s: PositiveFloat
    clear_after_s: float = Field(ge=0)
    stop_after_s: PositiveFloat

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.max_age_s < self.raise_after_s < self.stop_after_s:
            raise ValueError("need max_age_s < raise_after_s < stop_after_s")
        return self


class Mitigation(Model):
    speed_ratio: float = Field(gt=0, lt=1)
    coolant_boost: float = Field(ge=1)


class MaintenancePolicy(Model):
    early_inspection: bool
    warning_work_order_after_s: PositiveFloat
    advisory_work_order_after_s: PositiveFloat
    default_skills: dict[AssetType, str]


class TwinPolicy(Model):
    residuals: dict[AssetType, ResidualRule]
    limits: dict[AssetType, tuple[LimitRule, ...]]
    jam: JamRule
    signal_loss: SignalLossRule
    mitigation: Mitigation
    maintenance: MaintenancePolicy


# --- Scenarios (scenarios.yaml) ----------------------------------------------------------------


class FaultInjection(Model):
    at_s: float = Field(ge=0)
    failure_mode: FailureMode
    asset_id: str
    sensor_id: str | None = None  # SENSOR_DROPOUT only


class Scenario(Model):
    title: str
    description: str
    seed: int = Field(ge=0)
    duration_s: PositiveFloat
    initial_condition: Literal["warm", "cold"] = "warm"
    faults: tuple[FaultInjection, ...] = ()
    autonomous_failures: bool = False
    early_inspection: bool = False  # overrides the twin's maintenance policy


# --- Everything --------------------------------------------------------------------------------


class SensorInstance(Model):
    id: str
    asset_id: str
    spec: SensorSpec


class FactoryConfig(Model):
    layout: FactoryLayout
    physics: Physics
    failures: FailureCatalogue
    twin: TwinPolicy
    scenarios: dict[str, Scenario]

    @property
    def version(self) -> str:
        """Content hash, independent of YAML formatting and line endings."""
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(canonical.encode()).hexdigest()[:12]

    def asset(self, asset_id: str) -> Asset:
        for asset in self.layout.assets:
            if asset.id == asset_id:
                return asset
        raise KeyError(asset_id)

    def sensors(self) -> tuple[SensorInstance, ...]:
        return tuple(
            SensorInstance(id=f"{a.id}-{s.suffix}", asset_id=a.id, spec=s)
            for a in self.layout.assets
            for s in self.physics.sensors[a.type]
        )

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        self._check_assets()
        self._check_conveyors()
        self._check_engineers()
        self._check_failures()
        self._check_twin()
        for name, scenario in self.scenarios.items():
            for fault in scenario.faults:
                self.check_fault(fault, f"scenario {name}")
        return self

    def _check_assets(self) -> None:
        assets = self.layout.assets
        ids = [a.id for a in assets] + [a.id for a in self.layout.areas]
        if len(set(ids)) != len(ids):
            raise ValueError("asset and area IDs must be unique")
        counts = {t: sum(a.type is t for a in assets) for t in AssetType}
        if counts != EXPECTED_ASSETS:
            raise ValueError(f"expected assets {EXPECTED_ASSETS}, got {counts}")
        areas = {a.id for a in self.layout.areas}
        if unknown := [a.id for a in assets if a.area not in areas]:
            raise ValueError(f"assets in unknown areas: {unknown}")
        sensor_ids = [s.id for s in self.sensors()]
        if len(sensor_ids) != EXPECTED_SENSORS or len(set(sensor_ids)) != EXPECTED_SENSORS:
            raise ValueError(f"expected {EXPECTED_SENSORS} unique sensors, got {sensor_ids}")

    def _check_conveyors(self) -> None:
        by_type = {t: [a.id for a in self.layout.assets if a.type is t] for t in AssetType}
        if set(self.layout.conveyors) != set(by_type[AssetType.CONVEYOR]):
            raise ValueError("every conveyor asset needs exactly one layout")
        fed = [i.from_asset for c in self.layout.conveyors.values() for i in c.infeeds]
        if sorted(fed) != sorted(by_type[AssetType.CNC] + by_type[AssetType.ROBOT]):
            raise ValueError("every CNC and robot must feed exactly one conveyor")
        destinations = [c.discharge_to for c in self.layout.conveyors.values()]
        if len(set(destinations)) != len(destinations):
            raise ValueError("each conveyor needs its own destination")
        for conveyor_id, c in self.layout.conveyors.items():
            points = sorted(i.at_m for i in c.infeeds)
            if points[-1] >= c.length_m:
                raise ValueError(f"{conveyor_id}: an infeed lies beyond the belt")
            if any(b - a < c.part_spacing_m for a, b in pairwise(points)):
                raise ValueError(f"{conveyor_id}: infeeds are closer than the part spacing")

    def _check_engineers(self) -> None:
        owned = [a for e in self.layout.engineers for a in e.responsible_for]
        if sorted(owned) != sorted(a.id for a in self.layout.assets):
            raise ValueError("every asset needs exactly one responsible engineer")

    def _check_failures(self) -> None:
        if set(self.failures.modes) != set(FailureMode):
            raise ValueError("the catalogue must define every failure mode")
        skills = {s for e in self.layout.engineers for s in e.skills}
        for mode, spec in self.failures.modes.items():
            if spec.required_skill not in skills:
                raise ValueError(f"{mode}: nobody has the skill {spec.required_skill!r}")
            effects = set(spec.effects.model_dump(exclude_none=True))
            if not effects:
                raise ValueError(f"{mode}: has no effect")
            for asset_type in spec.asset_types:
                allowed = EFFECTS[asset_type] if spec.component else SENSOR_EFFECTS
                if not effects <= allowed:
                    raise ValueError(f"{mode}: {effects - allowed} can't affect {asset_type}")
                if spec.component is not None and spec.component not in COMPONENTS[asset_type]:
                    raise ValueError(f"{mode}: {asset_type} has no {spec.component}")

    def _check_twin(self) -> None:
        policy, physics = self.twin, self.physics
        skills = {s for e in self.layout.engineers for s in e.skills}
        for asset_type in AssetType:
            if (
                asset_type not in policy.residuals
                or asset_type not in policy.limits
                or policy.maintenance.default_skills.get(asset_type) not in skills
            ):
                raise ValueError(f"twin policy: incomplete for {asset_type}")
            installed = {s.kind for s in physics.sensors[asset_type]}
            limits = policy.limits[asset_type]
            watched = [r.kind for r in limits]
            if not {policy.residuals[asset_type].kind, *watched} <= installed:
                raise ValueError(f"twin policy: a rule for {asset_type} uses a missing sensor")
            if len(set(watched)) != len(watched):
                raise ValueError(f"twin policy: two limits for one {asset_type} sensor")
            suspects = {policy.residuals[asset_type].suspected} | {
                mode for r in limits for mode in (r.suspected_at_warning, r.suspected_at_critical)
            }
            for mode in suspects:
                if mode and asset_type not in self.failures.modes[mode].asset_types:
                    raise ValueError(f"twin policy: {mode} does not apply to {asset_type}")
        if policy.mitigation.coolant_boost not in physics.cnc.coolant_boost_levels:
            raise ValueError("twin policy: unsupported coolant boost")
        if policy.mitigation.speed_ratio < physics.speed_ratio_min:
            raise ValueError("twin policy: the derated speed is below the plant's minimum")

    def check_fault(self, fault: FaultInjection, context: str = "fault") -> None:
        asset = next((a for a in self.layout.assets if a.id == fault.asset_id), None)
        if asset is None:
            raise ValueError(f"{context}: unknown asset {fault.asset_id}")
        if asset.type not in self.failures.modes[fault.failure_mode].asset_types:
            raise ValueError(f"{context}: {fault.failure_mode} does not apply to {asset.id}")
        is_dropout = fault.failure_mode is FailureMode.SENSOR_DROPOUT
        if is_dropout != (fault.sensor_id is not None):
            raise ValueError(f"{context}: sensor_id is for SENSOR_DROPOUT, and required there")
        if is_dropout and fault.sensor_id not in {
            s.id for s in self.sensors() if s.asset_id == asset.id
        }:
            raise ValueError(f"{context}: {asset.id} has no sensor {fault.sensor_id}")


DEFAULT_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"


def load_config(directory: Path = DEFAULT_CONFIG_DIR) -> FactoryConfig:
    def read(name: str) -> object:
        return yaml.safe_load((directory / name).read_text(encoding="utf-8"))

    return FactoryConfig.model_validate(
        {
            "layout": read("factory.yaml"),
            "physics": read("physics.yaml"),
            "failures": read("failure_modes.yaml"),
            "twin": read("twin.yaml"),
            "scenarios": read("scenarios.yaml"),
        }
    )
