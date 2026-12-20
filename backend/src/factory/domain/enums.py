from enum import StrEnum


class AssetType(StrEnum):
    CNC = "CNC"
    ROBOT = "ROBOT"
    CONVEYOR = "CONVEYOR"


class ComponentType(StrEnum):
    SPINDLE = "SPINDLE"
    BEARING = "BEARING"
    COOLING_SYSTEM = "COOLING_SYSTEM"
    SERVO_MOTOR = "SERVO_MOTOR"
    GEARBOX = "GEARBOX"
    DRIVE_MOTOR = "DRIVE_MOTOR"
    BELT = "BELT"


COMPONENTS: dict[AssetType, tuple[ComponentType, ...]] = {
    AssetType.CNC: (ComponentType.SPINDLE, ComponentType.BEARING, ComponentType.COOLING_SYSTEM),
    AssetType.ROBOT: (ComponentType.SERVO_MOTOR, ComponentType.GEARBOX),
    AssetType.CONVEYOR: (ComponentType.DRIVE_MOTOR, ComponentType.BELT),
}


class SensorKind(StrEnum):
    TEMPERATURE = "temperature"
    VIBRATION = "vibration"
    MOTOR_CURRENT = "motor_current"
    BELT_SPEED = "belt_speed"


class Quality(StrEnum):
    GOOD = "GOOD"
    MISSING = "MISSING"  # no sample arrived this step; value is None
    STALE = "STALE"  # the last sample is repeated; see `sampled_at`


class OperatingState(StrEnum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    BLOCKED = "BLOCKED"
    STARVED = "STARVED"
    STOPPED = "STOPPED"
    MAINTENANCE = "MAINTENANCE"


class FailureMode(StrEnum):
    COOLING_DEGRADED = "COOLING_DEGRADED"
    COOLING_FAILURE = "COOLING_FAILURE"
    BEARING_WEAR = "BEARING_WEAR"
    CONVEYOR_JAM = "CONVEYOR_JAM"
    SENSOR_DROPOUT = "SENSOR_DROPOUT"


class PartStage(StrEnum):
    RAW_BUFFER = "RAW_BUFFER"
    MACHINING = "MACHINING"
    CNC_OUTPUT = "CNC_OUTPUT"
    TRANSFER = "TRANSFER"
    ASSEMBLY_BUFFER = "ASSEMBLY_BUFFER"
    ASSEMBLY = "ASSEMBLY"
    ROBOT_OUTPUT = "ROBOT_OUTPUT"
    OUTBOUND = "OUTBOUND"
    FINISHED = "FINISHED"
    SCRAPPED = "SCRAPPED"


class EngineerPhase(StrEnum):
    HOME = "HOME"
    WALKING_TO_ASSET = "WALKING_TO_ASSET"
    INSPECTING = "INSPECTING"
    AWAITING_DECISION = "AWAITING_DECISION"
    REPAIRING = "REPAIRING"
    RETURNING = "RETURNING"


class MaintenanceEventType(StrEnum):
    ENGINEER_DISPATCHED = "ENGINEER_DISPATCHED"
    ENGINEER_ARRIVED = "ENGINEER_ARRIVED"
    INSPECTION_FINDING = "INSPECTION_FINDING"
    REPAIR_STARTED = "REPAIR_STARTED"
    REPAIR_COMPLETED = "REPAIR_COMPLETED"
    ENGINEER_RETURNED = "ENGINEER_RETURNED"


class AckStatus(StrEnum):
    APPLIED = "APPLIED"
    REJECTED = "REJECTED"
