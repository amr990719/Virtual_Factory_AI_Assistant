"""What the knowledge graph needs to know about a step, in the form stored in the outbox.

A step that produces no durable causal change has no outbox row. The projector obtains raw
samples, the run clock, other events and operational snapshots from their PostgreSQL tables.
"""

from typing import Any

from factory.domain.commands import CommandOrigin
from factory.domain.enums import AckStatus
from factory.domain.events import AlertCleared, AlertRaised, ControlDecision, WorkOrderChanged
from factory.runtime.session import RunInfo, StepRecord

MachineKey = tuple[str, str, bool]
Payload = dict[str, Any]


def machine_keys(record: StepRecord) -> dict[str, MachineKey]:
    """What counts as a machine's state in the graph."""
    keys = {}
    for asset_id, tags in record.frame.tags.items():
        view = record.twin.assets[asset_id] if record.twin else None
        health = str(view.health) if view else "UNKNOWN"
        keys[asset_id] = (str(tags.operating_state), health, bool(view and view.derated))
    return keys


def run_payload(run: RunInfo) -> Payload:
    return {
        "run": {
            "scenario_id": run.scenario_id,
            "seed": run.seed,
            "status": "RUNNING",
            "started_at_utc": run.started_at_utc,
        }
    }


def run_end_payload(status: str) -> Payload:
    return {"run": {"status": status}}


def step_payload(record: StepRecord, previous: dict[str, MachineKey]) -> Payload | None:
    at = {"sequence": record.frame.sequence, "simulated_time": record.frame.simulated_time}
    payload: dict[str, list[Payload]] = {}

    def add(section: str, **fields: Any) -> None:
        payload.setdefault(section, []).append({**fields, **at})

    for asset_id, key in machine_keys(record).items():
        if previous.get(asset_id) != key:
            state, health, derated = key
            add(
                "machine_states",
                asset_id=asset_id,
                operating_state=state,
                health=health,
                derated=derated,
            )
    for event in record.events:
        match event.payload:
            case AlertRaised(a):
                add(
                    "alerts_raised",
                    alert_id=a.alert_id,
                    episode_id=a.episode_id,
                    asset_id=a.asset_id,
                    kind=str(a.kind),
                    severity=str(a.severity),
                    basis=str(a.basis),
                    message=a.message,
                    value=a.value,
                    threshold=a.threshold,
                    unit=a.unit,
                    expected=a.expected,
                    sensor_ids=list(a.sensor_ids),
                    suspected_cause=a.suspected and str(a.suspected),
                )
            case AlertCleared(alert_id, _, reason):
                add("alerts_cleared", alert_id=alert_id, reason=reason)
            case ControlDecision() as d:
                add(
                    "control_actions",
                    command_id=d.command_id,
                    origin=str(CommandOrigin.TWIN),
                    asset_id=event.asset_id,
                    episode_id=event.correlation_id,
                    action=d.action,
                    value=d.value,
                    reason=d.reason,
                    alert_id=d.alert_id,
                )
            case WorkOrderChanged(o, note):
                add(
                    "work_orders",
                    work_order_id=o.work_order_id,
                    episode_id=o.episode_id,
                    asset_id=o.asset_id,
                    priority=str(o.priority),
                    status=str(o.status),
                    required_skill=o.required_skill,
                    reason=o.reason,
                    note=note,
                    engineer_id=o.engineer_id,
                    confirmed_causes=[str(c) for c in o.confirmed_causes],
                    repaired_causes=[str(c) for c in o.repaired_causes],
                    created_at=o.created_at,
                )
            case _:
                pass
    for command in record.commands:
        # A twin's action is shown when it is decided; if the plant refuses it, it is marked.
        if command.origin is CommandOrigin.TWIN and command.status is AckStatus.REJECTED:
            add("control_rejected", command_id=command.command_id, rejection=command.reason)
        if command.origin is CommandOrigin.OPERATOR and command.status is AckStatus.APPLIED:
            add(
                "control_actions",
                command_id=command.command_id,
                origin=str(CommandOrigin.OPERATOR),
                asset_id=command.asset_id,
                episode_id=None,
                action=command.action,
                value=next((v for v in command.parameters.values() if v is not None), None),
                reason=None,  # the controls don't ask for one, and the projector says so
                alert_id=None,
            )
    return payload or None
