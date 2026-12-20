"""What the twin is told before a run: design data, people, the failure catalogue and its policy.

This is deliberately not the whole `FactoryConfig`. Scenarios, fault effects, repair times, sensor
noise and the failure schedule belong to the simulator, and the twin must not know them.
"""

from dataclasses import dataclass

from .config import (
    CncPhysics,
    ConveyorPhysics,
    Engineer,
    FactoryConfig,
    RobotPhysics,
    TwinPolicy,
)
from .enums import AssetType, ComponentType, FailureMode, SensorKind


@dataclass(frozen=True, slots=True)
class AssetKnowledge:
    id: str
    type: AssetType
    sensors: dict[SensorKind, str]
    units: dict[SensorKind, str]
    nominal_belt_speed_m_s: float | None


@dataclass(frozen=True, slots=True)
class FailureKnowledge:
    mode: FailureMode
    asset_types: tuple[AssetType, ...]
    component: ComponentType | None
    required_skill: str


@dataclass(frozen=True, slots=True)
class TwinKnowledge:
    ambient_c: float
    cnc: CncPhysics
    robot: RobotPhysics
    conveyor: ConveyorPhysics
    assets: tuple[AssetKnowledge, ...]
    engineers: tuple[Engineer, ...]
    failures: dict[FailureMode, FailureKnowledge]
    policy: TwinPolicy
    early_inspection: bool

    @classmethod
    def from_config(cls, config: FactoryConfig, early_inspection: bool = False) -> "TwinKnowledge":
        belts = config.layout.conveyors
        sensors = config.sensors()
        return cls(
            ambient_c=config.physics.ambient_c,
            cnc=config.physics.cnc,
            robot=config.physics.robot,
            conveyor=config.physics.conveyor,
            assets=tuple(
                AssetKnowledge(
                    id=a.id,
                    type=a.type,
                    sensors={s.spec.kind: s.id for s in sensors if s.asset_id == a.id},
                    units={s.spec.kind: s.spec.unit for s in sensors if s.asset_id == a.id},
                    nominal_belt_speed_m_s=belts[a.id].nominal_speed_m_s if a.id in belts else None,
                )
                for a in config.layout.assets
            ),
            engineers=config.layout.engineers,
            failures={
                mode: FailureKnowledge(mode, spec.asset_types, spec.component, spec.required_skill)
                for mode, spec in config.failures.modes.items()
            },
            policy=config.twin,
            early_inspection=early_inspection or config.twin.maintenance.early_inspection,
        )
