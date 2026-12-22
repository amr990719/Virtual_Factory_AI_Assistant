"""The plan: what a planner, model or router, may ask the server to do. Nothing else runs."""

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Intent(StrEnum):
    MACHINE_STATUS = "MACHINE_STATUS"  # without an asset: which machines have problems
    ABNORMAL_SENSORS = "ABNORMAL_SENSORS"
    LOCATION = "LOCATION"  # where an asset is, and who is responsible for it
    DOWNSTREAM = "DOWNSTREAM"
    REPAIR = "REPAIR"  # work orders, who repairs, how long it has been down
    TELEMETRY_TREND = "TELEMETRY_TREND"
    FIRST_SUSPICION = "FIRST_SUSPICION"  # when the twin first suspected, expected vs actual
    EVENT_TIMELINE = "EVENT_TIMELINE"
    EXPLAIN_STOP = "EXPLAIN_STOP"


NEEDS_ASSET = {
    Intent.LOCATION,
    Intent.DOWNSTREAM,
    Intent.REPAIR,
    Intent.TELEMETRY_TREND,
    Intent.FIRST_SUSPICION,
    Intent.EVENT_TIMELINE,
    Intent.EXPLAIN_STOP,
}
DESCRIPTIONS = {
    Intent.MACHINE_STATUS: "The machines that have problems now (stopped, in maintenance, "
    "unhealthy or with active alerts), or one named machine's current state and health",
    Intent.ABNORMAL_SENSORS: "The sensors behind the alerts active now, with their values and "
    "limits",
    Intent.LOCATION: "For one named asset: its area and the engineer responsible for it",
    Intent.DOWNSTREAM: "For one named asset: the assets that depend on it along the material flow",
    Intent.REPAIR: "For one named asset: its open work order, the engineer on it, and how long "
    "it has been down. Without an asset: the open work orders",
    Intent.TELEMETRY_TREND: "How an asset's readings developed over a time window",
    Intent.FIRST_SUSPICION: "When the twin first suspected a problem; expected and actual values",
    Intent.EVENT_TIMELINE: "What happened at an asset during a time window",
    Intent.EXPLAIN_STOP: "Why an asset was stopped, from the recorded rule evaluations",
}

MIN_WINDOW_S, MAX_WINDOW_S, DEFAULT_WINDOW_S = 10, 3600, 300
MAX_ASSETS = 5
MAX_CYPHER_CHARS = 2000

Kind = Literal["template", "generated_cypher", "unsupported"]
Reference = Literal["NAMED", "SELECTED", "PREVIOUS", "NONE"]


class QueryPlan(BaseModel):
    """Flat, so that providers with strict structured output can fill it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Kind
    intent: Intent | None
    asset_ids: list[str] = Field(max_length=MAX_ASSETS)
    reference: Reference
    window_s: int | None = Field(ge=MIN_WINDOW_S, le=MAX_WINDOW_S)
    cypher: str | None = Field(max_length=MAX_CYPHER_CHARS)


def unsupported() -> QueryPlan:
    return QueryPlan(
        kind="unsupported", intent=None, asset_ids=[], reference="NONE", window_s=None, cypher=None
    )


class InvalidPlan(Exception):
    """The server refused a plan. Counted in the evaluation."""


def check_plan(plan: QueryPlan, asset_ids: set[str], generated_cypher: bool) -> None:
    """Raises InvalidPlan unless the server can carry the plan out as it stands."""
    if plan.kind == "template" and plan.intent is None:
        raise InvalidPlan("a template plan needs an intent")
    if plan.kind != "template" and plan.intent is not None:
        raise InvalidPlan(f"a {plan.kind} plan has no intent")
    if plan.kind == "generated_cypher":
        if not generated_cypher:
            raise InvalidPlan("generated queries are switched off")
        if not plan.cypher:
            raise InvalidPlan("a generated_cypher plan needs the query")
    elif plan.cypher is not None:
        raise InvalidPlan("only a generated_cypher plan may carry a query")
    unknown = [a for a in plan.asset_ids if a not in asset_ids]
    if unknown:
        raise InvalidPlan(f"unknown asset {unknown[0][:64]!r}")
    if plan.reference == "NAMED" and not plan.asset_ids:
        raise InvalidPlan("reference NAMED needs asset_ids")
    if plan.reference != "NAMED" and plan.asset_ids:
        raise InvalidPlan(f"reference {plan.reference} takes no asset_ids")


def json_schema() -> dict[str, Any]:
    """For structured output. Every property is required and nullable where needed: strict mode."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["kind", "intent", "asset_ids", "reference", "window_s", "cypher"],
        "properties": {
            "kind": {"type": "string", "enum": ["template", "generated_cypher", "unsupported"]},
            "intent": {"type": ["string", "null"], "enum": [*[str(i) for i in Intent], None]},
            "asset_ids": {"type": "array", "items": {"type": "string"}},
            "reference": {"type": "string", "enum": ["NAMED", "SELECTED", "PREVIOUS", "NONE"]},
            "window_s": {"type": ["integer", "null"]},
            "cypher": {"type": ["string", "null"]},
        },
    }
