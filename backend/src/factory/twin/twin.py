"""The digital twin: observes, infers, decides. It never sees the plant, only its frames.

Life of a fault episode: alert → mitigation (warning) or stop (critical) → work order → inspection
→ repair → restart once every interlock passes. There is at most one open episode per asset, and at
most one work order per episode.
"""

from dataclasses import dataclass

from factory.domain.commands import (
    AssetCommand,
    AuthorizeRepair,
    Command,
    ReleaseEngineer,
    SetCoolantBoost,
    SetSpeed,
    StartAsset,
    StopAsset,
)
from factory.domain.enums import (
    AckStatus,
    AssetType,
    EngineerPhase,
    FailureMode,
    MaintenanceEventType,
    OperatingState,
)
from factory.domain.events import (
    AlertCleared,
    AlertKind,
    AlertRaised,
    AlertView,
    AssetHealthView,
    CommandRejected,
    ControlDecision,
    EpisodeClosed,
    EpisodeOpened,
    FactoryEvent,
    Health,
    HealthChanged,
    MaintenanceProgress,
    Payload,
    Priority,
    RestartEvaluated,
    RuleEvaluated,
    Severity,
    TwinSnapshot,
    WorkOrderChanged,
    WorkOrderStatus,
)
from factory.domain.knowledge import TwinKnowledge
from factory.domain.observation import CommandAck, MaintenanceEvent, ObservationFrame

from .maintenance import MaintenancePlanner, WorkOrder
from .monitor import AssetMonitor, Transition
from .rules import Rule

SEVERITY = {Severity.ADVISORY: 0, Severity.WARNING: 1, Severity.CRITICAL: 2}
AT_MACHINE = (EngineerPhase.INSPECTING, EngineerPhase.AWAITING_DECISION, EngineerPhase.REPAIRING)


@dataclass(frozen=True, slots=True)
class TwinOutput:
    commands: tuple[Command, ...]
    events: tuple[FactoryEvent, ...]
    snapshot: TwinSnapshot


@dataclass(slots=True)
class Episode:
    episode_id: str
    order: WorkOrder | None = None
    tripped: bool = False
    alert: AlertView | None = None  # the latest one of the highest severity


@dataclass(slots=True)
class AssetControl:
    """What the twin has done to an asset and not yet undone."""

    episode: Episode | None = None
    derated: bool = False
    speed_before: float = 1.0
    boost_before: float = 1.0
    stopped: bool = False  # stopped by the twin
    manual_stop: bool = False  # stopped by an operator, who must also restart it
    restarting: bool = False  # a start command is under way
    health: Health = Health.NORMAL
    checks: dict[str, bool] | None = None


class DigitalTwin:
    def __init__(self, knowledge: TwinKnowledge) -> None:
        self.knowledge = knowledge
        self.policy = knowledge.policy
        self.monitors = {a.id: AssetMonitor(a, knowledge) for a in knowledge.assets}
        self.controls = {a.id: AssetControl() for a in knowledge.assets}
        self.planner = MaintenancePlanner(knowledge, self._command_id, self._order_changed)
        self.alerts: dict[str, AlertView] = {}  # active ones, by rule ID
        self._frame: ObservationFrame | None = None
        self._events: list[FactoryEvent] = []
        self._commands: list[Command] = []
        self._pending: dict[str, Command] = {}  # sent, not yet acknowledged
        self._operator: dict[str, AssetCommand] = {}
        self._counts = {"TWIN": 0, "EP": 0, "AL": 0}

    # --- Interface ---

    def observe(self, frame: ObservationFrame) -> TwinOutput:
        self._frame = frame
        self._events, self._commands = [], []
        for ack in frame.acks:
            self._handle_ack(ack)
        for event in frame.maintenance_events:
            self._handle_maintenance(event)
        for monitor in self.monitors.values():
            for transition in monitor.update(frame):
                self._handle_transition(monitor, transition)
        for monitor in self.monitors.values():
            self._follow_up(monitor)
        for dispatch in self.planner.assign(frame):
            self._send(dispatch)
        return TwinOutput(tuple(self._commands), tuple(self._events), self._snapshot())

    def screen(self, command: AssetCommand) -> str | None:
        """Check an operator's command against the interlocks. Returns a reason to reject it."""
        control = self.controls.get(command.asset_id)
        if control is None:
            return None  # the plant rejects unknown assets
        limit = self.policy.mitigation
        reason = None
        match command:
            case StartAsset() if self._frame is not None:
                failed = [name for name, ok in self._checks(command.asset_id).items() if not ok]
                if failed:
                    reason = f"restart interlocks not met: {', '.join(failed)}"
            case SetSpeed() if control.derated and command.speed_ratio > limit.speed_ratio:
                reason = f"derated to {limit.speed_ratio:.0%} until the fault is resolved"
            case SetCoolantBoost() if control.derated and command.boost < limit.coolant_boost:
                reason = "coolant boost is needed until the fault is resolved"
            case _:
                pass
        if reason is None:
            self._operator[command.command_id] = command
        return reason

    # --- Bookkeeping ---

    @property
    def _now(self) -> float:
        assert self._frame is not None
        return self._frame.simulated_time

    def _new_id(self, prefix: str) -> str:
        self._counts[prefix] += 1
        return f"{prefix}-{self._counts[prefix]:04d}"

    def _command_id(self) -> str:
        return self._new_id("TWIN")

    def _emit(self, asset_id: str, payload: Payload, episode_id: str | None = None) -> None:
        assert self._frame is not None
        episode = self.controls[asset_id].episode
        self._events.append(
            FactoryEvent(
                sequence=self._frame.sequence,
                index=len(self._events),
                simulated_time=self._now,
                asset_id=asset_id,
                event_type=type(payload).__name__,
                correlation_id=episode_id or (episode.episode_id if episode else None),
                payload=payload,
            )
        )

    def _send(self, command: Command) -> None:
        self._commands.append(command)
        self._pending[command.command_id] = command

    def _control(
        self,
        command: AssetCommand,
        value: float | None,
        reason: str,
        alert: AlertView | None = None,
    ) -> None:
        self._send(command)
        self._emit(
            command.asset_id,
            ControlDecision(
                command.command_id,
                type(command).__name__,
                value,
                reason,
                alert.alert_id if alert else None,
            ),
        )

    def _order_changed(self, order: WorkOrder, note: str) -> None:
        self._emit(order.asset_id, WorkOrderChanged(order.view(), note), order.episode_id)

    # --- Acknowledgements ---

    def _handle_ack(self, ack: CommandAck) -> None:
        operator_command = self._operator.pop(ack.command_id, None)
        if operator_command is not None:
            if ack.status is AckStatus.APPLIED:
                self._operator_applied(operator_command)
            return
        command = self._pending.pop(ack.command_id, None)
        if command is None:
            return
        if ack.status is AckStatus.REJECTED:
            self._command_rejected(command, ack.reason or "no reason given")
        elif isinstance(command, StartAsset):
            self._finish_episode(command.asset_id, "restarted")

    def _operator_applied(self, command: AssetCommand) -> None:
        control = self.controls[command.asset_id]
        if isinstance(command, StopAsset):
            control.manual_stop = True
        elif isinstance(command, StartAsset):
            control.manual_stop = False
            if control.stopped:
                self._restore_settings(command.asset_id)
                self._finish_episode(command.asset_id, "restarted by an operator")
        elif isinstance(command, SetSpeed):
            control.speed_before = command.speed_ratio  # also the speed to restore later
        elif isinstance(command, SetCoolantBoost):
            control.boost_before = command.boost

    def _command_rejected(self, command: Command, reason: str) -> None:
        match command:
            case AuthorizeRepair() | ReleaseEngineer():
                order = self.planner.orders[command.work_order_id]
                self._emit(order.asset_id, CommandRejected(command.command_id, reason))
                if isinstance(command, AuthorizeRepair):
                    self._send(ReleaseEngineer(self._command_id(), order.work_order_id))
                    self.planner.end_visit(order, self._now)
                return
            case StartAsset():
                self.controls[command.asset_id].restarting = False  # evaluated again below
            case StopAsset() | SetSpeed() | SetCoolantBoost():
                pass
            case _:
                order = self.planner.orders[command.work_order_id]
                self.planner.dispatch_failed(order, reason, self._now)
        self._emit(command.asset_id, CommandRejected(command.command_id, reason))

    # --- Alerts and reactions ---

    def _handle_transition(self, monitor: AssetMonitor, transition: Transition) -> None:
        rule, spec = transition.rule, transition.rule.spec
        if transition.raised:
            episode = self._episode_for_new_alert(monitor.asset.id)
            self._record_rule(monitor, rule, True)
            alert = self._raise_alert(monitor, rule, episode)
            self._react(monitor, episode, alert)
            return
        self._record_rule(monitor, rule, False)
        raised_at = self.alerts[spec.rule_id].raised_at
        self._clear_alert(monitor.asset.id, rule, "condition no longer met")
        warning = spec.severity is Severity.WARNING and spec.kind is AlertKind.LIMIT
        open_episode = self.controls[monitor.asset.id].episode
        order = open_episode.order if open_episode else None
        unseen = order is None or (order.closed and raised_at > order.updated_at)
        if warning and open_episode and unseen:
            self._need_work_order(
                monitor.asset.id,
                open_episode,
                Priority.LOW,
                monitor.suspected(rule),
                "planned inspection: derating cleared the warning, the cause remains",
            )

    def _episode_for_new_alert(self, asset_id: str) -> Episode:
        control = self.controls[asset_id]
        episode = control.episode
        if episode is None:
            episode = control.episode = Episode(self._new_id("EP"))
            self._emit(asset_id, EpisodeOpened(episode.episode_id))
        return episode

    def _record_rule(self, monitor: AssetMonitor, rule: Rule, triggered: bool) -> None:
        spec = rule.spec
        self._emit(
            monitor.asset.id,
            RuleEvaluated(
                spec.rule_id,
                triggered,
                spec.sensor_ids,
                rule.value,
                spec.threshold if triggered else spec.clear_below,
                spec.hold_s if triggered else spec.clear_hold_s,
            ),
        )

    def _raise_alert(self, monitor: AssetMonitor, rule: Rule, episode: Episode) -> AlertView:
        spec = rule.spec
        assert rule.value is not None
        sensors = monitor.asset.sensors
        models_this_sensor = sensors[monitor.residual_policy.kind] in spec.sensor_ids
        alert = AlertView(
            alert_id=self._new_id("AL"),
            episode_id=episode.episode_id,
            asset_id=monitor.asset.id,
            rule_id=spec.rule_id,
            kind=spec.kind,
            severity=spec.severity,
            basis=spec.basis,
            message=spec.message,
            raised_at=self._now,
            sensor_ids=spec.sensor_ids,
            readings={sensors[kind]: value for kind, value in monitor.values.items()},
            value=rule.value,
            threshold=spec.threshold,
            unit=spec.unit,
            expected=monitor.model.value if models_this_sensor else None,
            suspected=monitor.suspected(rule),
        )
        self.alerts[spec.rule_id] = alert
        if episode.alert is None or SEVERITY[alert.severity] >= SEVERITY[episode.alert.severity]:
            episode.alert = alert
        self._emit(monitor.asset.id, AlertRaised(alert))
        return alert

    def _clear_alert(self, asset_id: str, rule: Rule, reason: str) -> None:
        alert = self.alerts.pop(rule.spec.rule_id)
        payload = AlertCleared(alert.alert_id, alert.rule_id, reason)
        self._emit(asset_id, payload, alert.episode_id)

    def _react(self, monitor: AssetMonitor, episode: Episode, alert: AlertView) -> None:
        asset_id = alert.asset_id
        if alert.severity is Severity.CRITICAL:
            episode.tripped = True
            self._stop(monitor, alert.message, alert)
            self._need_work_order(
                asset_id, episode, Priority.URGENT, alert.suspected, alert.message
            )
        elif alert.severity is Severity.WARNING:
            self._mitigate(monitor, alert)
            if alert.kind is AlertKind.SIGNAL_LOSS:
                self._need_work_order(
                    asset_id, episode, Priority.HIGH, alert.suspected, alert.message
                )
        elif self.knowledge.early_inspection:
            self._need_work_order(
                asset_id,
                episode,
                Priority.LOW,
                alert.suspected,
                f"early inspection: {alert.message}",
            )

    def _mitigate(self, monitor: AssetMonitor, alert: AlertView) -> None:
        asset_id = monitor.asset.id
        control = self.controls[asset_id]
        if control.derated:
            return
        assert self._frame is not None
        control.derated = True
        tags = self._frame.tags[asset_id]
        control.speed_before = tags.speed_setpoint_ratio
        control.boost_before = tags.coolant_boost or 1.0
        limit = self.policy.mitigation
        speed = min(limit.speed_ratio, control.speed_before)
        self._control(SetSpeed(self._command_id(), asset_id, speed), speed, alert.message, alert)
        if monitor.asset.type is AssetType.CNC:
            boost = max(limit.coolant_boost, control.boost_before)
            command = SetCoolantBoost(self._command_id(), asset_id, boost)
            self._control(command, boost, alert.message, alert)

    def _stop(self, monitor: AssetMonitor, reason: str, alert: AlertView | None = None) -> None:
        control = self.controls[monitor.asset.id]
        if control.stopped and not control.restarting:
            return
        control.stopped = True
        control.restarting = False
        control.checks = None
        # An operator may have stopped it already, or a restart may be on its way: stop regardless.
        self._control(StopAsset(self._command_id(), monitor.asset.id), None, reason, alert)

    def _need_work_order(
        self,
        asset_id: str,
        episode: Episode,
        priority: Priority,
        suspected: FailureMode | None,
        reason: str,
    ) -> None:
        if episode.order is None:
            episode.order = self.planner.open(
                episode.episode_id, asset_id, priority, suspected, reason, self._now
            )
        elif episode.order.closed:
            self.planner.reopen(episode.order, priority, suspected, reason, self._now)
        else:
            self.planner.escalate(episode.order, priority, suspected, reason, self._now)

    # --- Maintenance ---

    def _handle_maintenance(self, event: MaintenanceEvent) -> None:
        order = self.planner.orders.get(event.work_order_id)
        if order is None:
            return
        self._emit(
            order.asset_id,
            MaintenanceProgress(
                event.event_type, order.work_order_id, event.engineer_id, event.failure_modes
            ),
            order.episode_id,
        )
        planner, now = self.planner, self._now
        match event.event_type:
            case MaintenanceEventType.ENGINEER_DISPATCHED:
                pass  # the assignment was recorded when it was decided
            case MaintenanceEventType.ENGINEER_ARRIVED:
                planner.set_status(order, WorkOrderStatus.INSPECTING, "engineer arrived", now)
            case MaintenanceEventType.INSPECTION_FINDING:
                self._decide_after_inspection(order, event)
            case MaintenanceEventType.REPAIR_STARTED:
                planner.set_status(order, WorkOrderStatus.REPAIRING, "repair started", now)
            case MaintenanceEventType.REPAIR_COMPLETED:
                order.repaired += [m for m in event.failure_modes if m not in order.repaired]
                planner.end_visit(order, now)
                if not order.remaining:
                    self.monitors[order.asset_id].rebase()
            case MaintenanceEventType.ENGINEER_RETURNED:
                planner.engineer_returned(order)

    def _decide_after_inspection(self, order: WorkOrder, event: MaintenanceEvent) -> None:
        cause = self.planner.choose_repair(order, event.failure_modes)
        if cause is None:
            self._send(ReleaseEngineer(self._command_id(), order.work_order_id))
            self.planner.end_visit(order, self._now)
            return
        found = ", ".join(event.failure_modes)
        self.planner.set_status(order, order.status, f"inspection confirmed {found}", self._now)
        episode = self.controls[order.asset_id].episode
        alert = episode.alert if episode else None
        self._stop(self.monitors[order.asset_id], f"planned stop to repair {cause}", alert)
        self._send(AuthorizeRepair(self._command_id(), order.work_order_id, cause))

    # --- Every step ---

    def _follow_up(self, monitor: AssetMonitor) -> None:
        asset_id = monitor.asset.id
        control = self.controls[asset_id]
        self._act_on_lasting_alerts(monitor)
        if control.stopped and not control.restarting:
            self._consider_restart(asset_id)
        elif control.episode is not None and not control.stopped:
            self._consider_closing(monitor)
        if monitor.health is not control.health:
            self._emit(asset_id, HealthChanged(control.health, monitor.health))
            control.health = monitor.health

    def _act_on_lasting_alerts(self, monitor: AssetMonitor) -> None:
        asset_id = monitor.asset.id
        control = self.controls[asset_id]
        for rule_id in monitor.rules:
            alert = self.alerts.get(rule_id)
            if alert is None or control.episode is None:
                continue
            order = control.episode.order
            if order is None or order.closed:
                # After a visit, the wait starts again: the repair may still have to take effect.
                since = alert.raised_at if order is None else max(alert.raised_at, order.updated_at)
                self._plan_for_lasting_alert(control.episode, alert, self._now - since)
            silence = monitor.rules[rule_id].value if alert.kind is AlertKind.SIGNAL_LOSS else None
            if (silence or 0.0) >= self.policy.signal_loss.stop_after_s and not control.stopped:
                self._stop(monitor, f"{alert.message} for too long", alert)

    def _plan_for_lasting_alert(self, episode: Episode, alert: AlertView, age_s: float) -> None:
        """Not urgent enough to act on at once, but not something to live with either."""
        policy, loss = self.policy.maintenance, self.policy.signal_loss
        if alert.kind is AlertKind.SIGNAL_LOSS and age_s >= loss.raise_after_s + loss.clear_after_s:
            priority, why = Priority.HIGH, "the signal is still lost"
        elif alert.kind is AlertKind.RESIDUAL and age_s >= policy.advisory_work_order_after_s:
            priority, why = Priority.LOW, "the advisory has not gone away"
        elif alert.kind is AlertKind.LIMIT and age_s >= policy.warning_work_order_after_s:
            priority, why = Priority.NORMAL, "derating has not cleared the warning"
        else:
            return
        reason = f"{why}: {alert.message}"
        self._need_work_order(alert.asset_id, episode, priority, alert.suspected, reason)

    def _checks(self, asset_id: str) -> dict[str, bool]:
        """The restart interlocks. All of them must pass, for the twin and for an operator."""
        assert self._frame is not None
        monitor = self.monitors[asset_id]
        episode = self.controls[asset_id].episode
        order = episode.order if episode else None
        needs_repair = episode is not None and (episode.tripped or order is not None)
        engineers = self._frame.engineers.values()
        return {
            "repair_complete": not needs_repair or (order is not None and order.closed),
            "readings_valid": monitor.readings_valid,
            "cooled_down": monitor.cooled_down,
            "no_active_warning": not monitor.has_active_warning,
            "engineer_clear": not any(
                e.asset_id == asset_id and e.phase in AT_MACHINE for e in engineers
            ),
            "not_locked_out": monitor.state is not OperatingState.MAINTENANCE,
        }

    def _consider_restart(self, asset_id: str) -> None:
        control = self.controls[asset_id]
        checks = {**self._checks(asset_id), "no_manual_stop": not control.manual_stop}
        allowed = all(checks.values())
        if checks != control.checks:
            control.checks = checks
            self._emit(asset_id, RestartEvaluated(allowed, checks))
        if allowed:
            control.restarting = True
            self._restore_settings(asset_id)
            start = StartAsset(self._command_id(), asset_id)
            self._control(start, None, "every restart interlock passed")

    def _consider_closing(self, monitor: AssetMonitor) -> None:
        """End an episode that needs no restart: nothing was wrong, or it went away.

        An advisory that outlives the inspection keeps the episode open, at full speed, until it
        clears or is due for another inspection.
        """
        asset_id = monitor.asset.id
        control = self.controls[asset_id]
        assert control.episode is not None
        order = control.episode.order
        quiet = not any(r.active for r in monitor.rules.values())
        if order is not None and order.closed and not monitor.has_active_warning:
            self._restore_settings(asset_id)
            if quiet:
                self._finish_episode(asset_id, "inspection found no fault")
        elif order is None and quiet:
            self._restore_settings(asset_id)
            self._finish_episode(asset_id, "cleared by itself")

    def _restore_settings(self, asset_id: str) -> None:
        control = self.controls[asset_id]
        if not control.derated:
            return
        control.derated = False
        reason = "the fault is resolved"
        speed = control.speed_before
        self._control(SetSpeed(self._command_id(), asset_id, speed), speed, reason)
        if self.monitors[asset_id].asset.type is AssetType.CNC:
            boost = control.boost_before
            self._control(SetCoolantBoost(self._command_id(), asset_id, boost), boost, reason)

    def _finish_episode(self, asset_id: str, outcome: str) -> None:
        control = self.controls[asset_id]
        for transition in self.monitors[asset_id].release_latches():
            self._clear_alert(asset_id, transition.rule, "latch released at restart")
        control.stopped = False
        control.restarting = False
        control.checks = None
        self._close_episode(asset_id, outcome)

    def _close_episode(self, asset_id: str, outcome: str) -> None:
        control = self.controls[asset_id]
        if control.episode is not None:
            self._emit(asset_id, EpisodeClosed(control.episode.episode_id, outcome))
            control.episode = None

    # --- Output ---

    def _snapshot(self) -> TwinSnapshot:
        assert self._frame is not None
        assets = {}
        for asset_id, monitor in self.monitors.items():
            control = self.controls[asset_id]
            assets[asset_id] = AssetHealthView(
                asset_id=asset_id,
                health=monitor.health,
                expected_kind=monitor.residual_policy.kind,
                expected=monitor.model.value,
                residual=monitor.residual,
                alert_ids=tuple(
                    self.alerts[rule_id].alert_id
                    for rule_id in monitor.rules
                    if rule_id in self.alerts
                ),
                episode_id=control.episode.episode_id if control.episode else None,
                derated=control.derated,
                stopped_by_twin=control.stopped,
                restart_checks=control.checks,
            )
        return TwinSnapshot(
            sequence=self._frame.sequence,
            simulated_time=self._now,
            assets=assets,
            alerts=tuple(self.alerts.values()),
            work_orders=tuple(o.view() for o in self.planner.orders.values() if not o.closed),
        )
