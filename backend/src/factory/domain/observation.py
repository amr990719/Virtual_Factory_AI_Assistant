"""What leaves the plant.

`ObservationFrame` is the twin's entire view of the world. It carries measured readings, PLC-style
tags, acknowledgements and maintenance progress. Latent truth (cooling efficiency, wear, injected
faults) must never be added here; `tests/test_boundaries.py` guards that.

`FloorSnapshot` is the presentation view: where every tracked part is. It is observable too, but
the twin's rules do not need it.

Times are simulated seconds. Positions are metres on the floor plan (x east, y north).
"""

from dataclasses import dataclass

from .enums import (
    AckStatus,
    EngineerPhase,
    FailureMode,
    MaintenanceEventType,
    OperatingState,
    PartStage,
    Quality,
    SensorKind,
)


@dataclass(frozen=True, slots=True)
class SensorReading:
    sensor_id: str
    asset_id: str
    kind: SensorKind
    unit: str
    value: float | None
    quality: Quality
    sampled_at: float | None


@dataclass(frozen=True, slots=True)
class AssetTags:
    """Controller-side values. These are not installed sensors.

    `load`, `speed_actual_ratio` and `power_w` are the values that applied during the step that
    ended at the frame's `simulated_time`.
    """

    asset_id: str
    operating_state: OperatingState
    speed_setpoint_ratio: float
    speed_actual_ratio: float | None  # None for conveyors: belt speed is a measured sensor
    load: float
    power_w: float
    coolant_boost: float | None  # CNC only
    parts_completed: int
    cycle_id: str | None
    phase: str | None
    phase_started_at: float | None
    phase_progress: float | None
    energy_kwh: float
    downtime_s: float


@dataclass(frozen=True, slots=True)
class CommandAck:
    command_id: str
    status: AckStatus
    acknowledged_at: float
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class MaintenanceEvent:
    event_type: MaintenanceEventType
    occurred_at: float
    work_order_id: str
    engineer_id: str
    asset_id: str
    # INSPECTION_FINDING: every cause found (empty means nothing wrong was found).
    # REPAIR_STARTED / REPAIR_COMPLETED: the cause that was worked on.
    failure_modes: tuple[FailureMode, ...] = ()


@dataclass(frozen=True, slots=True)
class EngineerStatus:
    engineer_id: str
    phase: EngineerPhase
    x: float
    y: float
    work_order_id: str | None
    asset_id: str | None
    phase_started_at: float
    phase_ends_at: float | None  # None when it isn't known in advance, as in an inspection


@dataclass(frozen=True, slots=True)
class BufferLevel:
    buffer_id: str
    count: int
    capacity: int


@dataclass(frozen=True, slots=True)
class ProductionCounters:
    parts_created: int
    parts_finished: int
    parts_scrapped: int
    work_in_progress: int
    throughput_per_hour: float
    energy_kwh: float


@dataclass(frozen=True, slots=True)
class ObservationFrame:
    sequence: int
    simulated_time: float
    readings: dict[str, SensorReading]
    tags: dict[str, AssetTags]
    buffers: dict[str, BufferLevel]
    engineers: dict[str, EngineerStatus]
    production: ProductionCounters
    acks: tuple[CommandAck, ...]
    maintenance_events: tuple[MaintenanceEvent, ...]


@dataclass(frozen=True, slots=True)
class PartView:
    part_id: str
    stage: PartStage
    owner_id: str  # buffer or asset that holds the part
    position_m: float | None  # distance along the belt; None off a conveyor
    slot: int | None  # index in a buffer; None elsewhere


@dataclass(frozen=True, slots=True)
class FloorSnapshot:
    sequence: int
    simulated_time: float
    parts: tuple[PartView, ...]
