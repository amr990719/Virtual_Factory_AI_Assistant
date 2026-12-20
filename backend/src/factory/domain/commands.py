"""Control and maintenance commands: the only way to influence the plant.

A command is queued by its issuer and applied at the start of the next step. The plant answers
each one with a `CommandAck` in the following `ObservationFrame`.
"""

from dataclasses import dataclass
from enum import StrEnum

from .enums import AckStatus, FailureMode


@dataclass(frozen=True, slots=True)
class SetSpeed:
    command_id: str
    asset_id: str
    speed_ratio: float


@dataclass(frozen=True, slots=True)
class SetCoolantBoost:
    command_id: str
    asset_id: str
    boost: float


@dataclass(frozen=True, slots=True)
class StopAsset:
    command_id: str
    asset_id: str


@dataclass(frozen=True, slots=True)
class StartAsset:
    command_id: str
    asset_id: str


@dataclass(frozen=True, slots=True)
class DispatchEngineer:
    """Send an engineer to an asset. They walk there, inspect, then wait for a decision."""

    command_id: str
    work_order_id: str
    engineer_id: str
    asset_id: str


@dataclass(frozen=True, slots=True)
class AuthorizeRepair:
    """Let the waiting engineer repair the given cause. Rejected unless the asset is stopped."""

    command_id: str
    work_order_id: str
    failure_mode: FailureMode


@dataclass(frozen=True, slots=True)
class ReleaseEngineer:
    """Send the waiting engineer home without any (further) repair."""

    command_id: str
    work_order_id: str


class CommandOrigin(StrEnum):
    TWIN = "TWIN"
    OPERATOR = "OPERATOR"
    DEMO = "DEMO"  # fault injection: simulator-only, the twin is never told


@dataclass(frozen=True, slots=True)
class CommandRecord:
    """A command that was decided on in this step, and what became of it."""

    command_id: str
    origin: CommandOrigin
    action: str
    asset_id: str | None
    parameters: dict[str, str | float | None]
    status: AckStatus
    reason: str | None  # for a rejection, by the twin's interlocks or by the plant


AssetCommand = SetSpeed | SetCoolantBoost | StopAsset | StartAsset
MaintenanceCommand = DispatchEngineer | AuthorizeRepair | ReleaseEngineer
Command = AssetCommand | MaintenanceCommand
