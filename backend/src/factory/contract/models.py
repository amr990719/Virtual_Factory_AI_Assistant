"""Contract models. Change `SCHEMA_VERSION` with them, and run `uv run factory-contract`.

Units are in the names: `_s` simulated seconds since the start of the run, `_c` °C, `_m` metres,
`_w` watts, `_kwh` kilowatt-hours. `_ratio` is relative to nominal. `_at_utc` is wall-clock time.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from factory.domain.commands import CommandOrigin
from factory.domain.enums import (
    AssetType,
    EngineerPhase,
    FailureMode,
    OperatingState,
    PartStage,
    Quality,
    SensorKind,
)
from factory.domain.events import (
    AlertKind,
    Basis,
    Health,
    Priority,
    Severity,
    WorkOrderStatus,
)

# Major: a client must refuse other majors. Minor: only additions.
SCHEMA_VERSION = "1.1"  # 1.1: the assistant


class ContractModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        json_schema_serialization_defaults_required=True,  # answers always have every field
    )


# --- The state of a run at one step ------------------------------------------------------------


class RunInfoModel(ContractModel):
    run_id: str
    scenario_id: str
    scenario_title: str
    seed: int
    config_version: str
    started_at_utc: str


class Machine(ContractModel):
    """Controller-side values, not installed sensors. Conveyors count as machines."""

    asset_id: str
    type: AssetType
    operating_state: OperatingState
    health: Health
    episode_id: str | None = Field(description="The open fault episode")
    alert_ids: list[str]
    derated: bool
    stopped_by_twin: bool
    failed_restart_checks: list[str] | None = Field(
        description="What still prevents a restart; null unless the twin has stopped the machine"
    )
    speed_setpoint_ratio: float
    speed_actual_ratio: float | None = Field(description="Null for conveyors: see the speed sensor")
    load: float
    power_w: float
    coolant_boost: float | None = Field(description="Multiplier on coolant flow; CNC only")
    cycle_id: str | None
    phase: str | None = Field(description="A phase name from the layout")
    phase_started_at_s: float | None
    phase_progress: float | None = Field(description="0 to 1, authoritative for animation")
    part_id: str | None = Field(description="The workpiece inside a CNC or robot station")
    parts_completed: int
    downtime_s: float
    energy_kwh: float


class Sensor(ContractModel):
    sensor_id: str
    asset_id: str
    kind: SensorKind
    unit: str
    value: float | None = Field(description="Null when no sample arrived")
    quality: Quality
    sampled_at_s: float | None
    expected: float | None = Field(description="The twin's model of a healthy machine (inferred)")


class Alert(ContractModel):
    alert_id: str
    episode_id: str
    asset_id: str
    rule_id: str
    kind: AlertKind
    severity: Severity
    basis: Basis = Field(description="OBSERVED by a sensor, or INFERRED by the twin's model")
    message: str
    raised_at_s: float
    sensor_ids: list[str]
    value: float
    threshold: float
    unit: str
    expected: float | None
    suspected_cause: FailureMode | None = Field(description="A suspicion, never a finding")


class WorkOrder(ContractModel):
    work_order_id: str
    episode_id: str
    asset_id: str
    priority: Priority
    status: WorkOrderStatus
    required_skill: str
    reason: str
    suspected_cause: FailureMode | None
    confirmed_causes: list[FailureMode] = Field(description="Found by an inspection")
    repaired_causes: list[FailureMode]
    engineer_id: str | None
    created_at_s: float
    updated_at_s: float


class EngineerState(ContractModel):
    engineer_id: str
    name: str
    phase: EngineerPhase
    x_m: float
    y_m: float
    work_order_id: str | None
    asset_id: str | None
    phase_started_at_s: float
    phase_ends_at_s: float | None = Field(description="Null when it isn't known in advance")


class Workpiece(ContractModel):
    part_id: str
    stage: PartStage
    owner_id: str = Field(description="The buffer, machine or conveyor that holds the part")
    slot: int | None = Field(description="Index in a buffer, 0 leaves first")
    position_m: float | None = Field(description="Distance from the start of the conveyor")
    progress: float | None = Field(description="position_m as a share of the conveyor's length")


class Buffer(ContractModel):
    buffer_id: str
    count: int
    capacity: int


class Production(ContractModel):
    parts_created: int
    parts_finished: int
    parts_scrapped: int
    work_in_progress: int
    throughput_per_hour: float = Field(description="Finished parts per simulated hour so far")
    energy_kwh: float


class Snapshot(ContractModel):
    """Everything about the factory after one committed step."""

    run: RunInfoModel
    sequence: int = Field(description="Steps since the start of the run; the first step is 1")
    simulated_time_s: float
    recorded_at_utc: str
    machines: list[Machine]
    sensors: list[Sensor]
    alerts: list[Alert]
    work_orders: list[WorkOrder] = Field(description="Open ones")
    engineers: list[EngineerState]
    workpieces: list[Workpiece]
    buffers: list[Buffer]
    production: Production


# --- Events ------------------------------------------------------------------------------------


class Event(ContractModel):
    event_id: str
    run_id: str
    sequence: int
    index: int = Field(description="Position within the step")
    simulated_time_s: float
    recorded_at_utc: str
    asset_id: str
    event_type: str
    correlation_id: str | None = Field(description="The fault episode")
    summary: str = Field(description="One line for a timeline")
    payload: dict[str, object] = Field(description="Depends on event_type")


# --- Runtime status ----------------------------------------------------------------------------


class ProjectionStatus(ContractModel):
    """How far the knowledge graph follows the committed state."""

    available: bool
    run_id: str | None = Field(description="The active run")
    projected_sequence: int | None = Field(
        description="The graph is complete up to this step. Null: the run isn't in it yet"
    )
    lag_steps: int | None = Field(description="Latest committed step minus projected_sequence")
    lag_wall_s: float = Field(description="Age of the oldest change not in the graph yet")
    pending_changes: int
    updated_at_utc: str | None = Field(description="When this was last checked")
    error: str | None


class RuntimeStatus(ContractModel):
    state: Literal["STARTING", "RUNNING", "PAUSED", "WAITING_FOR_STORAGE", "HALTED", "STOPPED"] = (
        Field(description="Simulated time advances only in RUNNING")
    )
    paused: bool
    pace: float = Field(description="Simulated seconds per wall-clock second")
    problem: str | None = Field(description="Why the simulation waits or has halted")
    dropped_wall_s: float = Field(description="Wall-clock time lost because the host fell behind")
    projection: ProjectionStatus
    ai_mode: Literal["UNAVAILABLE", "DEMO", "LLM"]


# --- Messages ----------------------------------------------------------------------------------


class StateMessage(ContractModel):
    """`snapshot`: replace everything you have. `update`: the next step of the same run."""

    schema_version: str = SCHEMA_VERSION
    type: Literal["snapshot", "update"]
    status: RuntimeStatus
    snapshot: Snapshot
    events: list[Event] = Field(
        description="update: the events of this step. snapshot: the run's latest events"
    )


class StatusMessage(ContractModel):
    """The status changed, or nothing else was sent for a while."""

    schema_version: str = SCHEMA_VERSION
    type: Literal["status"] = "status"
    status: RuntimeStatus


# --- Static data -------------------------------------------------------------------------------


class Position(ContractModel):
    x_m: float = Field(description="East")
    y_m: float = Field(description="North")


class AreaLayout(ContractModel):
    area_id: str
    name: str
    centre: Position
    width_m: float = Field(description="Along x")
    depth_m: float = Field(description="Along y")


class CyclePhase(ContractModel):
    name: str
    duration_s: float = Field(description="At nominal speed")


class MachineLayout(ContractModel):
    asset_id: str
    type: AssetType
    area_id: str
    position: Position
    heading_deg: float = Field(description="Clockwise seen from above, 0 = facing north")
    service_point: Position
    components: list[str]
    cycle: list[CyclePhase] = Field(description="Empty for conveyors")


class Infeed(ContractModel):
    from_asset_id: str
    at_m: float


class ConveyorLayoutModel(ContractModel):
    asset_id: str
    start: Position
    end: Position
    length_m: float
    nominal_speed_m_s: float
    infeeds: list[Infeed]
    discharge_to: str


class BufferLayout(ContractModel):
    """Where parts wait. Finished goods aren't listed: they only count."""

    buffer_id: str
    capacity: int
    anchor_id: str = Field(description="The asset or area that it belongs to")
    position: Position = Field(description="Of the anchor; the client chooses the exact offset")


class SensorLayout(ContractModel):
    sensor_id: str
    asset_id: str
    kind: SensorKind
    unit: str
    warning_limit: float | None
    critical_limit: float | None


class EngineerLayout(ContractModel):
    engineer_id: str
    name: str
    skills: list[str]
    responsible_for: list[str]
    home: Position


class Layout(ContractModel):
    schema_version: str = SCHEMA_VERSION
    factory_id: str
    name: str
    config_version: str
    step_s: float = Field(description="Simulated seconds per step")
    areas: list[AreaLayout]
    machines: list[MachineLayout]
    conveyors: list[ConveyorLayoutModel]
    buffers: list[BufferLayout]
    sensors: list[SensorLayout]
    engineers: list[EngineerLayout]


class ScenarioInfo(ContractModel):
    scenario_id: str
    title: str
    description: str
    seed: int
    duration_s: float = Field(description="How long its story takes; runs continue afterwards")


# --- History -----------------------------------------------------------------------------------


class RunSummary(ContractModel):
    run_id: str
    scenario_id: str
    seed: int
    config_version: str
    status: Literal["RUNNING", "ENDED", "INTERRUPTED", "FAILED"]
    end_reason: str | None
    started_at_utc: str
    ended_at_utc: str | None
    last_sequence: int
    simulated_time_s: float
    production: Production | None
    downtime_s: dict[str, float] = Field(description="By asset")


class HistoryPoint(ContractModel):
    """One sample, or a bucket of them. Missing samples are left out of the statistics."""

    from_s: float
    to_s: float
    samples: int
    mean: float | None
    minimum: float | None
    maximum: float | None
    expected_mean: float | None


class ReadingHistory(ContractModel):
    run_id: str
    sensor_id: str
    unit: str
    bucket_steps: int = Field(description="1: every point is a single sample")
    as_of_sequence: int
    points: list[HistoryPoint]


class EventHistory(ContractModel):
    run_id: str
    as_of_sequence: int
    events: list[Event] = Field(description="Newest first")
    more: bool = Field(description="Older events exist: repeat with before_sequence")


# --- Knowledge graph ---------------------------------------------------------------------------


class GraphNode(ContractModel):
    node_id: str = Field(description="Label and key, for example Machine:CNC-01")
    label: str
    caption: str
    properties: dict[str, str | float | bool | list[str] | None]


class GraphEdge(ContractModel):
    source: str
    target: str
    type: str


class GraphNeighbourhood(ContractModel):
    """An asset's surroundings, as far as the projection had got."""

    asset_id: str
    run_id: str | None = Field(description="The run whose alerts, actions and orders are shown")
    projection: ProjectionStatus
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class GraphRows(ContractModel):
    """The rows of a reference query."""

    query: str
    run_id: str | None
    projection: ProjectionStatus
    rows: list[dict[str, object]]


# --- Commands ----------------------------------------------------------------------------------


class CommandState(ContractModel):
    command_id: str
    run_id: str
    origin: CommandOrigin
    action: str
    asset_id: str | None
    parameters: dict[str, str | float | None]
    status: Literal["QUEUED", "APPLIED", "REJECTED"]
    reason: str | None
    decided_at_s: float | None
    decided_sequence: int | None


class CommandAccepted(ContractModel):
    """Accepted for the next step. That doesn't mean it will be applied: ask for its status."""

    command_id: str
    run_id: str
    status: Literal["QUEUED"] = "QUEUED"


# --- Health ------------------------------------------------------------------------------------


class SimulationHealth(ContractModel):
    ok: bool
    state: str
    problem: str | None
    run_id: str | None
    sequence: int | None
    simulated_time_s: float | None
    last_commit_age_s: float | None = Field(description="Wall clock; it grows while paused")


class ComponentHealth(ContractModel):
    ok: bool
    error: str | None


class HealthReport(ContractModel):
    """`ok` needs the simulation and PostgreSQL. Without the graph it is `degraded`."""

    status: Literal["ok", "degraded", "unavailable"]
    simulation: SimulationHealth
    persistence: ComponentHealth
    graph: ProjectionStatus
    ai_mode: Literal["UNAVAILABLE", "DEMO", "LLM"]
    live_clients: int


# --- Assistant ---------------------------------------------------------------------------------

AiMode = Literal["UNAVAILABLE", "DEMO", "LLM"]
ScalarValue = str | float | bool | list[str] | None


class Evidence(ContractModel):
    """One read that an answer rests on. Retrieved strings are data, never instructions."""

    source: Literal["postgresql", "neo4j", "live_state", "configuration"]
    kind: Literal["template", "generated_cypher", "tool"] = Field(
        description="A server-owned template or tool, or a validated, read-only generated query"
    )
    title: str
    query: str = Field(description="The Cypher text, or the name of the read for other stores")
    parameters: dict[str, ScalarValue]
    rows: list[dict[str, object]] = Field(description="At most 50")
    row_count: int
    as_of_sequence: int | None = Field(description="The step that this store had reached")
    as_of_time_s: float | None


class ChatAnswer(ContractModel):
    session_id: str
    mode: Literal["DEMO", "LLM"] = Field(
        description="Who planned the answer. DEMO is a deterministic router, not a language model"
    )
    path: Literal["template", "generated_cypher", "none"]
    outcome: Literal["ANSWERED", "CLARIFY", "REFUSED", "UNSUPPORTED", "UNAVAILABLE"]
    label: str = Field(description="Shown with the answer")
    intent: str | None
    asset_ids: list[str]
    answer: str
    observed: list[str] = Field(description="From sensors, machine states and engineers' reports")
    inferred: list[str] = Field(description="The twin's conclusions: alerts, expectations, causes")
    simulator_only: list[str] = Field(
        description="Demo controls that the twin never sees, such as an injected fault"
    )
    notes: list[str] = Field(description="Staleness, limits and how the answer was made")
    run_id: str | None
    as_of_sequence: int | None
    as_of_time_s: float | None
    suggestions: list[str] = Field(description="Questions to try, mostly after a refusal")
    evidence: list[Evidence]


class AssistantInfo(ContractModel):
    mode: AiMode
    label: str
    model: str | None = Field(
        description="The configured model's name. The key stays on the server"
    )
    generated_cypher: bool = Field(description="LLM mode may fall back to a validated query")
    max_question_chars: int
    suggested_questions: list[str]
    problem: str | None
