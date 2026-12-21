"""Request bodies. All but `ChatRequest` need the header `X-Admin-Token`."""

import uuid
from typing import Annotated, Literal

from pydantic import Field

from factory.domain.enums import FailureMode

from .models import ContractModel

NAME = r"^[A-Za-z0-9_-]+$"  # every ID, scenario and type has this form
AssetId = Annotated[str, Field(max_length=64, pattern=NAME, examples=["CNC-01"])]
RunId = Annotated[
    str | None,
    Field(
        max_length=64,
        pattern=NAME,
        description="Refuse the request unless this run is the active one",
    ),
]


class StopAssetRequest(ContractModel):
    action: Literal["StopAsset"]
    asset_id: AssetId
    run_id: RunId = None


class StartAssetRequest(ContractModel):
    action: Literal["StartAsset"]
    asset_id: AssetId
    run_id: RunId = None


class SetSpeedRequest(ContractModel):
    action: Literal["SetSpeed"]
    asset_id: AssetId
    speed_ratio: float = Field(gt=0, le=2, allow_inf_nan=False, description="1 is nominal speed")
    run_id: RunId = None


class SetCoolantBoostRequest(ContractModel):
    action: Literal["SetCoolantBoost"]
    asset_id: AssetId
    boost: float = Field(ge=1, le=2, allow_inf_nan=False, description="CNC only")
    run_id: RunId = None


CommandRequest = Annotated[
    StopAssetRequest | StartAssetRequest | SetSpeedRequest | SetCoolantBoostRequest,
    Field(discriminator="action"),
]


class FaultRequest(ContractModel):
    """Break something in the simulated factory. The twin isn't told."""

    failure_mode: FailureMode
    asset_id: AssetId
    sensor_id: str | None = Field(
        default=None, max_length=64, pattern=NAME, description="SENSOR_DROPOUT only"
    )
    run_id: RunId = None


class StartRunRequest(ContractModel):
    """End the active run, which stays in the history, and start another."""

    scenario_id: str = Field(max_length=64, pattern=NAME, examples=["cooling_failure"])
    seed: int | None = Field(
        default=None, ge=0, lt=2**53, description="Default: the scenario's own seed"
    )
    paused: bool = Field(default=False, description="Stop after the first step")


class PaceRequest(ContractModel):
    pace: float = Field(description="1, 5 or 10 simulated seconds per second")


MAX_QUESTION_CHARS = 500


class ChatRequest(ContractModel):
    """A question for the assistant. It reads committed state and can't change anything."""

    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    session_id: str | None = Field(
        default=None, max_length=64, pattern=NAME, description="Keeps the context of follow-ups"
    )
    selected_asset_id: str | None = Field(
        default=None, max_length=64, pattern=NAME, description="What the user has selected"
    )
    run_id: uuid.UUID | None = Field(default=None, description="Default: the active run")
