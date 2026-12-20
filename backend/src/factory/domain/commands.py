"""Control and maintenance commands: the only way to influence the plant.

A command is queued by its issuer and applied at the start of the next step. The plant answers
each one with a `CommandAck` in the following `ObservationFrame`.
"""

from dataclasses import dataclass

from .enums import FailureMode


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


AssetCommand = SetSpeed | SetCoolantBoost | StopAsset | StartAsset
MaintenanceCommand = DispatchEngineer | AuthorizeRepair | ReleaseEngineer
Command = AssetCommand | MaintenanceCommand
