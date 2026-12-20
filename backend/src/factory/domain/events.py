"""Typed events and snapshots that the twin publishes.

`basis` separates what was measured (OBSERVED) from what the twin concluded (INFERRED). A suspected
failure mode stays a suspicion until a work order lists it as a confirmed cause.
"""

from dataclasses import dataclass
from enum import StrEnum

from .enums import FailureMode, MaintenanceEventType, SensorKind


class Health(StrEnum):
    NORMAL = "NORMAL"
    ADVISORY = "ADVISORY"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"


class Severity(StrEnum):
    ADVISORY = "ADVISORY"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class AlertKind(StrEnum):
    RESIDUAL = "RESIDUAL"
    LIMIT = "LIMIT"
    JAM = "JAM"
    SIGNAL_LOSS = "SIGNAL_LOSS"


class Basis(StrEnum):
    OBSERVED = "OBSERVED"
    INFERRED = "INFERRED"


class Priority(StrEnum):
    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    URGENT = "URGENT"


class WorkOrderStatus(StrEnum):
    QUEUED = "QUEUED"
    ASSIGNED = "ASSIGNED"
    INSPECTING = "INSPECTING"
    REPAIRING = "REPAIRING"
    COMPLETED = "COMPLETED"
    NO_FAULT_FOUND = "NO_FAULT_FOUND"


CLOSED_STATUSES = (WorkOrderStatus.COMPLETED, WorkOrderStatus.NO_FAULT_FOUND)


# --- Views -------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AlertView:
    alert_id: str
    episode_id: str
    asset_id: str
    rule_id: str
    kind: AlertKind
    severity: Severity
    basis: Basis
    message: str
    raised_at: float
    sensor_ids: tuple[str, ...]
    readings: dict[str, float | None]  # every measurement of the asset at that moment
    value: float  # what the rule compared with its threshold
    threshold: float
    unit: str
    expected: float | None  # the model's value for the sensor, where it has one
    suspected: FailureMode | None


@dataclass(frozen=True, slots=True)
class WorkOrderView:
    work_order_id: str
    episode_id: str
    asset_id: str
    priority: Priority
    status: WorkOrderStatus
    required_skill: str
    reason: str
    suspected: FailureMode | None
    confirmed_causes: tuple[FailureMode, ...]
    repaired_causes: tuple[FailureMode, ...]
    engineer_id: str | None
    created_at: float
    updated_at: float


@dataclass(frozen=True, slots=True)
class AssetHealthView:
    asset_id: str
    health: Health
    expected_kind: SensorKind
    expected: float | None
    residual: float | None
    alert_ids: tuple[str, ...]
    episode_id: str | None
    derated: bool
    stopped_by_twin: bool
    restart_checks: dict[str, bool] | None  # None unless the asset waits for a restart


@dataclass(frozen=True, slots=True)
class TwinSnapshot:
    sequence: int
    simulated_time: float
    assets: dict[str, AssetHealthView]
    alerts: tuple[AlertView, ...]
    work_orders: tuple[WorkOrderView, ...]  # open ones


# --- Event payloads ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RuleEvaluated:
    rule_id: str
    triggered: bool  # False: the rule cleared
    sensor_ids: tuple[str, ...]
    value: float | None
    threshold: float
    held_s: float


@dataclass(frozen=True, slots=True)
class AlertRaised:
    alert: AlertView


@dataclass(frozen=True, slots=True)
class AlertCleared:
    alert_id: str
    rule_id: str
    reason: str


@dataclass(frozen=True, slots=True)
class HealthChanged:
    previous: Health
    current: Health


@dataclass(frozen=True, slots=True)
class EpisodeOpened:
    episode_id: str


@dataclass(frozen=True, slots=True)
class EpisodeClosed:
    episode_id: str
    outcome: str


@dataclass(frozen=True, slots=True)
class ControlDecision:
    command_id: str
    action: str
    value: float | None
    reason: str
    alert_id: str | None


@dataclass(frozen=True, slots=True)
class CommandRejected:
    command_id: str
    reason: str


@dataclass(frozen=True, slots=True)
class WorkOrderChanged:
    work_order: WorkOrderView
    note: str


@dataclass(frozen=True, slots=True)
class MaintenanceProgress:
    """What an engineer reported: observed, unlike the twin's own conclusions."""

    progress: MaintenanceEventType
    work_order_id: str
    engineer_id: str
    failure_modes: tuple[FailureMode, ...]


@dataclass(frozen=True, slots=True)
class RestartEvaluated:
    allowed: bool
    checks: dict[str, bool]


Payload = (
    RuleEvaluated
    | AlertRaised
    | AlertCleared
    | HealthChanged
    | EpisodeOpened
    | EpisodeClosed
    | ControlDecision
    | CommandRejected
    | WorkOrderChanged
    | MaintenanceProgress
    | RestartEvaluated
)


@dataclass(frozen=True, slots=True)
class FactoryEvent:
    """`event_type` is the payload's class name. `correlation_id` is the fault episode, if any."""

    sequence: int
    index: int  # position within the step
    simulated_time: float
    asset_id: str
    event_type: str
    correlation_id: str | None
    payload: Payload
