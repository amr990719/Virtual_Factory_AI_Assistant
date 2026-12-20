"""Turns committed steps and the configuration into contract models."""

import uuid
from dataclasses import asdict

from factory.domain.config import Engineer, FactoryConfig, FactoryLayout, MachineCycle, Point
from factory.domain.enums import COMPONENTS, AssetType, PartStage
from factory.domain.events import (
    AlertCleared,
    AlertRaised,
    AlertView,
    CommandRejected,
    ControlDecision,
    EpisodeClosed,
    EpisodeOpened,
    FactoryEvent,
    Health,
    HealthChanged,
    MaintenanceProgress,
    RestartEvaluated,
    RuleEvaluated,
    WorkOrderChanged,
    WorkOrderView,
)
from factory.domain.observation import FloorSnapshot
from factory.runtime.session import RunInfo, StepRecord

from . import models as m

EVENT_NAMESPACE = uuid.UUID("6e1c0a52-6f0c-4d0e-9d5c-0f6a1d1f7b11")


def event_id(run_id: str, sequence: int, index: int) -> str:
    """The same event always gets the same ID, also when a commit is repeated."""
    return str(uuid.uuid5(EVENT_NAMESPACE, f"{run_id}/{sequence}/{index}"))


def describe(event: FactoryEvent) -> str:
    """One line for a timeline."""
    match event.payload:
        case AlertRaised(alert):
            expected = "" if alert.expected is None else f", expected {alert.expected:.1f}"
            suspected = f", suspected {alert.suspected}" if alert.suspected else ""
            return (
                f"{alert.severity} ({alert.basis.lower()}): {alert.message}: "
                f"{alert.value:.1f} {alert.unit}, limit {alert.threshold:g}{expected}{suspected}"
            )
        case AlertCleared(rule_id=rule_id, reason=reason):
            return f"cleared {rule_id.split(':', 1)[1]}: {reason}"
        case RuleEvaluated(rule_id=rule_id, triggered=triggered, value=value, threshold=limit):
            shown = "no reading" if value is None else f"{value:.1f}"
            verb = "triggered" if triggered else "cleared"
            return f"rule {rule_id.split(':', 1)[1]} {verb}: {shown}, limit {limit:g}"
        case HealthChanged(previous, current):
            return f"health {previous} → {current}"
        case EpisodeOpened(episode_id):
            return f"episode {episode_id} opened"
        case EpisodeClosed(outcome=outcome):
            return f"episode closed: {outcome}"
        case ControlDecision(action=action, value=value, reason=reason):
            return f"{action}{'' if value is None else f' {value:g}'}: {reason}"
        case CommandRejected(command_id, reason):
            return f"the plant rejected {command_id}: {reason}"
        case WorkOrderChanged(order, note):
            who = f" {order.engineer_id}" if order.engineer_id else ""
            return f"{order.work_order_id} {order.status} ({order.priority}){who}: {note}"
        case MaintenanceProgress(progress, work_order_id, engineer_id, modes):
            found = f": {', '.join(modes)}" if modes else ""
            text = progress.replace("_", " ").lower()
            return f"{work_order_id} {engineer_id}: {text}{found}"
        case RestartEvaluated(allowed, checks):
            failed = ", ".join(name for name, ok in checks.items() if not ok)
            return "restart allowed" if allowed else f"restart blocked: {failed}"


def build_events(record: StepRecord) -> list[m.Event]:
    return [
        m.Event(
            event_id=event_id(record.run_id, e.sequence, e.index),
            run_id=record.run_id,
            sequence=e.sequence,
            index=e.index,
            simulated_time_s=e.simulated_time,
            recorded_at_utc=record.recorded_at_utc,
            asset_id=e.asset_id,
            event_type=e.event_type,
            correlation_id=e.correlation_id,
            summary=describe(e),
            payload=asdict(e.payload),
        )
        for e in record.events
    ]


def build_alert(alert: AlertView) -> m.Alert:
    return m.Alert(
        alert_id=alert.alert_id,
        episode_id=alert.episode_id,
        asset_id=alert.asset_id,
        rule_id=alert.rule_id,
        kind=alert.kind,
        severity=alert.severity,
        basis=alert.basis,
        message=alert.message,
        raised_at_s=alert.raised_at,
        sensor_ids=list(alert.sensor_ids),
        value=alert.value,
        threshold=alert.threshold,
        unit=alert.unit,
        expected=alert.expected,
        suspected_cause=alert.suspected,
    )


def build_work_order(order: WorkOrderView) -> m.WorkOrder:
    return m.WorkOrder(
        work_order_id=order.work_order_id,
        episode_id=order.episode_id,
        asset_id=order.asset_id,
        priority=order.priority,
        status=order.status,
        required_skill=order.required_skill,
        reason=order.reason,
        suspected_cause=order.suspected,
        confirmed_causes=list(order.confirmed_causes),
        repaired_causes=list(order.repaired_causes),
        engineer_id=order.engineer_id,
        created_at_s=order.created_at,
        updated_at_s=order.updated_at,
    )


class SnapshotBuilder:
    def __init__(self, config: FactoryConfig) -> None:
        self.config = config
        self._types = {a.id: a.type for a in config.layout.assets}
        self._names = {e.id: e.name for e in config.layout.engineers}
        self._lengths = {i: c.length_m for i, c in config.layout.conveyors.items()}

    def snapshot(self, run: RunInfo, record: StepRecord, floor: FloorSnapshot) -> m.Snapshot:
        frame, twin = record.frame, record.twin
        return m.Snapshot(
            run=m.RunInfoModel(
                run_id=run.run_id,
                scenario_id=run.scenario_id,
                scenario_title=self.config.scenarios[run.scenario_id].title,
                seed=run.seed,
                config_version=run.config_version,
                started_at_utc=run.started_at_utc,
            ),
            sequence=frame.sequence,
            simulated_time_s=frame.simulated_time,
            recorded_at_utc=record.recorded_at_utc,
            machines=self._machines(record, floor),
            sensors=[
                m.Sensor(
                    sensor_id=r.sensor_id,
                    asset_id=r.asset_id,
                    kind=r.kind,
                    unit=r.unit,
                    value=r.value,
                    quality=r.quality,
                    sampled_at_s=r.sampled_at,
                    expected=expected_value(record, r.sensor_id),
                )
                for r in frame.readings.values()
            ],
            alerts=[build_alert(a) for a in twin.alerts] if twin else [],
            work_orders=[build_work_order(o) for o in twin.work_orders] if twin else [],
            engineers=[
                m.EngineerState(
                    engineer_id=e.engineer_id,
                    name=self._names[e.engineer_id],
                    phase=e.phase,
                    x_m=e.x,
                    y_m=e.y,
                    work_order_id=e.work_order_id,
                    asset_id=e.asset_id,
                    phase_started_at_s=e.phase_started_at,
                    phase_ends_at_s=e.phase_ends_at,
                )
                for e in frame.engineers.values()
            ],
            workpieces=[
                m.Workpiece(
                    part_id=p.part_id,
                    stage=p.stage,
                    owner_id=p.owner_id,
                    slot=p.slot,
                    position_m=p.position_m,
                    progress=None
                    if p.position_m is None
                    else min(1.0, p.position_m / self._lengths[p.owner_id]),
                )
                for p in floor.parts
            ],
            buffers=[
                m.Buffer(buffer_id=b.buffer_id, count=b.count, capacity=b.capacity)
                for b in frame.buffers.values()
            ],
            production=build_production(record),
        )

    def _machines(self, record: StepRecord, floor: FloorSnapshot) -> list[m.Machine]:
        in_station = {
            p.owner_id: p.part_id
            for p in floor.parts
            if p.stage in (PartStage.MACHINING, PartStage.ASSEMBLY)
        }
        machines = []
        for asset_id, t in record.frame.tags.items():
            view = record.twin.assets[asset_id] if record.twin else None
            checks = view.restart_checks if view else None
            machines.append(
                m.Machine(
                    asset_id=asset_id,
                    type=self._types[asset_id],
                    operating_state=t.operating_state,
                    health=view.health if view else Health.UNKNOWN,
                    episode_id=view.episode_id if view else None,
                    alert_ids=list(view.alert_ids) if view else [],
                    derated=view.derated if view else False,
                    stopped_by_twin=view.stopped_by_twin if view else False,
                    failed_restart_checks=None
                    if checks is None
                    else [name for name, ok in checks.items() if not ok],
                    speed_setpoint_ratio=t.speed_setpoint_ratio,
                    speed_actual_ratio=t.speed_actual_ratio,
                    load=t.load,
                    power_w=t.power_w,
                    coolant_boost=t.coolant_boost,
                    cycle_id=t.cycle_id,
                    phase=t.phase,
                    phase_started_at_s=t.phase_started_at,
                    phase_progress=t.phase_progress,
                    part_id=in_station.get(asset_id),
                    parts_completed=t.parts_completed,
                    downtime_s=t.downtime_s,
                    energy_kwh=t.energy_kwh,
                )
            )
        return machines


def expected_value(record: StepRecord, sensor_id: str) -> float | None:
    """The twin's expected value for this sensor, if its model covers it."""
    reading = record.frame.readings[sensor_id]
    if record.twin is None:
        return None
    view = record.twin.assets[reading.asset_id]
    return view.expected if view.expected_kind is reading.kind else None


def build_production(record: StepRecord) -> m.Production:
    return m.Production(**asdict(record.frame.production))


def _position(point: Point) -> m.Position:
    return m.Position(x_m=point.x, y_m=point.y)


def build_layout(config: FactoryConfig) -> m.Layout:
    layout = config.layout
    cycles: dict[AssetType, MachineCycle] = {
        AssetType.CNC: layout.process.cnc,
        AssetType.ROBOT: layout.process.robot,
    }

    def phases(asset_type: AssetType) -> list[m.CyclePhase]:
        cycle = cycles.get(asset_type)
        if cycle is None:
            return []
        return [m.CyclePhase(name=p.name, duration_s=p.duration_s) for p in cycle.phases]

    def engineer(e: Engineer) -> m.EngineerLayout:
        return m.EngineerLayout(
            engineer_id=e.id,
            name=e.name,
            skills=list(e.skills),
            responsible_for=list(e.responsible_for),
            home=_position(e.home),
        )

    limits = {(t, r.kind): r for t, rules in config.twin.limits.items() for r in rules}
    sensors = []
    for s in config.sensors():
        limit = limits.get((config.asset(s.asset_id).type, s.spec.kind))
        sensors.append(
            m.SensorLayout(
                sensor_id=s.id,
                asset_id=s.asset_id,
                kind=s.spec.kind,
                unit=s.spec.unit,
                warning_limit=limit.warning if limit else None,
                critical_limit=limit.critical if limit else None,
            )
        )
    return m.Layout(
        factory_id=layout.id,
        name=layout.name,
        config_version=config.version,
        step_s=config.physics.dt_s,
        areas=[
            m.AreaLayout(
                area_id=a.id,
                name=a.name,
                centre=_position(a.centre),
                width_m=a.width,
                depth_m=a.depth,
            )
            for a in layout.areas
        ],
        machines=[
            m.MachineLayout(
                asset_id=a.id,
                type=a.type,
                area_id=a.area,
                position=_position(a.position),
                heading_deg=a.heading_deg,
                service_point=_position(a.service_point),
                components=list(COMPONENTS[a.type]),
                cycle=phases(a.type),
            )
            for a in layout.assets
        ],
        conveyors=[
            m.ConveyorLayoutModel(
                asset_id=asset_id,
                start=_position(c.start),
                end=_position(c.end),
                length_m=c.length_m,
                nominal_speed_m_s=c.nominal_speed_m_s,
                infeeds=[m.Infeed(from_asset_id=i.from_asset, at_m=i.at_m) for i in c.infeeds],
                discharge_to=c.discharge_to,
            )
            for asset_id, c in layout.conveyors.items()
        ],
        buffers=_buffers(layout),
        sensors=sensors,
        engineers=[engineer(e) for e in layout.engineers],
    )


def _buffers(layout: FactoryLayout) -> list[m.BufferLayout]:
    process = layout.process
    raw = next(a for a in layout.areas if a.id == "AREA-RAW")
    fixed = [("RAW-BUFFER", process.raw.capacity, raw.id, raw.centre)]
    for asset_id, conveyor in layout.conveyors.items():
        if conveyor.discharge_to == "ASSEMBLY-BUFFER":
            size = process.assembly_buffer_capacity
            fixed.append(("ASSEMBLY-BUFFER", size, asset_id, conveyor.end))
    outputs = {
        AssetType.CNC: process.cnc.output_capacity,
        AssetType.ROBOT: process.robot.output_capacity,
    }
    fixed += [
        (f"{a.id}-OUT", outputs[a.type], a.id, a.position)
        for a in layout.assets
        if a.type in outputs
    ]
    return [
        m.BufferLayout(buffer_id=i, capacity=size, anchor_id=anchor, position=_position(point))
        for i, size, anchor, point in fixed
    ]


def build_scenarios(config: FactoryConfig) -> list[m.ScenarioInfo]:
    return [
        m.ScenarioInfo(
            scenario_id=i,
            title=s.title,
            description=s.description,
            seed=s.seed,
            duration_s=s.duration_s,
        )
        for i, s in config.scenarios.items()
    ]
