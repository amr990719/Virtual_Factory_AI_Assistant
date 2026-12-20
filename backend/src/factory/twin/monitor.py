"""Watches one asset: readings and their quality, the expected-behaviour model, and the rules."""

from dataclasses import dataclass

from factory.domain.config import LimitRule
from factory.domain.enums import AssetType, FailureMode, OperatingState, Quality, SensorKind
from factory.domain.events import AlertKind, Basis, Health, Severity
from factory.domain.knowledge import AssetKnowledge, TwinKnowledge
from factory.domain.observation import ObservationFrame

from .model import (
    ExpectedCncTemperature,
    ExpectedConveyorCurrent,
    ExpectedModel,
    ExpectedRobotTemperature,
)
from .rules import Hold, Rule, RuleSpec


@dataclass(frozen=True, slots=True)
class Transition:
    rule: Rule
    raised: bool


class AssetMonitor:
    def __init__(self, asset: AssetKnowledge, knowledge: TwinKnowledge) -> None:
        self.asset = asset
        self.policy = knowledge.policy
        self.model = _expected_model(asset, knowledge)
        self.residual_policy = self.policy.residuals[asset.type]
        self.limits = {limit.kind: limit for limit in self.policy.limits[asset.type]}
        self.state = OperatingState.IDLE
        self.values: dict[SensorKind, float | None] = dict.fromkeys(asset.sensors)
        self.residual: float | None = None
        self._last_good: dict[SensorKind, float] = {}
        self._previous_time: float | None = None
        self._rebase = False
        self._cooldown = {kind: Hold(r.restart_hold_s) for kind, r in self.limits.items()}
        self.cooled_down = False
        self.rules = {spec.rule_id: Rule(spec) for spec in self._rule_specs()}

    # --- Rules ---

    def _rule_specs(self) -> list[RuleSpec]:
        asset, policy = self.asset, self.policy
        r = self.residual_policy
        specs = [
            RuleSpec(
                f"{asset.id}:residual",
                AlertKind.RESIDUAL,
                Severity.ADVISORY,
                Basis.INFERRED,
                r.message,
                (asset.sensors[r.kind],),
                r.threshold,
                asset.units[r.kind],
                r.hold_s,
                r.clear,
                r.clear_hold_s,
            )
        ]
        for kind, limit in self.limits.items():
            name = kind.replace("_", " ").capitalize()
            sensor, unit = (asset.sensors[kind],), asset.units[kind]
            specs += [
                RuleSpec(
                    f"{asset.id}:{kind}:warning",
                    AlertKind.LIMIT,
                    Severity.WARNING,
                    Basis.OBSERVED,
                    f"{name} above the warning limit",
                    sensor,
                    limit.warning,
                    unit,
                    limit.warning_hold_s,
                    limit.clear,
                    limit.clear_hold_s,
                ),
                RuleSpec(
                    f"{asset.id}:{kind}:critical",
                    AlertKind.LIMIT,
                    Severity.CRITICAL,
                    Basis.OBSERVED,
                    f"{name} above the critical limit",
                    sensor,
                    limit.critical,
                    unit,
                    limit.critical_hold_s,
                    limit.restart_below,
                    limit.restart_hold_s,
                    latched=True,
                ),
            ]
        if asset.type is AssetType.CONVEYOR:
            specs.append(
                RuleSpec(
                    f"{asset.id}:jam",
                    AlertKind.JAM,
                    Severity.CRITICAL,
                    Basis.OBSERVED,
                    "Belt jammed: slow belt and high motor current",
                    tuple(asset.sensors.values()),
                    policy.jam.current_above_ratio,
                    "× expected current",
                    policy.jam.hold_s,
                    policy.jam.current_above_ratio,
                    policy.jam.clear_hold_s,
                    latched=True,
                )
            )
        loss = policy.signal_loss
        specs += [
            RuleSpec(
                f"{asset.id}:{kind}:lost",
                AlertKind.SIGNAL_LOSS,
                Severity.WARNING,
                Basis.OBSERVED,
                f"No valid {kind.replace('_', ' ')} reading",
                (sensor,),
                loss.raise_after_s,
                "s without a reading",
                0.0,
                loss.max_age_s,
                loss.clear_after_s,
            )
            for kind, sensor in asset.sensors.items()
        ]
        return specs

    def update(self, frame: ObservationFrame) -> list[Transition]:
        now = frame.simulated_time
        tags = frame.tags[self.asset.id]
        self.state = tags.operating_state
        self._read_sensors(frame, now)

        dt = 0.0 if self._previous_time is None else now - self._previous_time
        self._previous_time = now
        self.model.step(tags, dt)
        measured = self.values[self.residual_policy.kind]
        transitions = []
        if self.model.value is None or self._rebase:
            if measured is not None:
                self.model.value = measured
                self._rebase = False
            residual_rule = self.rules[f"{self.asset.id}:residual"]
            if residual_rule.active:
                residual_rule.reset()
                transitions.append(Transition(residual_rule, False))
        expected = self.model.value
        self.residual = None if measured is None or expected is None else measured - expected

        inputs = self._rule_inputs(tags.speed_setpoint_ratio, now)
        for rule_id, rule in self.rules.items():
            changed = rule.update(inputs[rule_id], now)
            if changed is not None:
                transitions.append(Transition(rule, changed))

        cooled = []
        for kind, limit in self.limits.items():
            value = self.values[kind]
            below = None if value is None else value < limit.restart_below
            cooled.append(self._cooldown[kind].update(below, now))
        self.cooled_down = all(cooled)
        return transitions

    def _read_sensors(self, frame: ObservationFrame, now: float) -> None:
        for kind, sensor_id in self.asset.sensors.items():
            reading = frame.readings[sensor_id]
            fresh = (
                reading.quality is Quality.GOOD
                and reading.sampled_at is not None
                and now - reading.sampled_at <= self.policy.signal_loss.max_age_s
            )
            self.values[kind] = reading.value if fresh else None
            if self.values[kind] is not None or kind not in self._last_good:
                self._last_good[kind] = now

    def _rule_inputs(self, speed_setpoint: float, now: float) -> dict[str, float | None]:
        prefix = self.asset.id
        inputs: dict[str, float | None] = {f"{prefix}:residual": self.residual}
        for kind in self.limits:
            inputs[f"{prefix}:{kind}:warning"] = self.values[kind]
            inputs[f"{prefix}:{kind}:critical"] = self.values[kind]
        for kind in self.asset.sensors:
            inputs[f"{prefix}:{kind}:lost"] = now - self._last_good[kind]
        if self.asset.type is AssetType.CONVEYOR:
            inputs[f"{prefix}:jam"] = self._jam_ratio(speed_setpoint)
        return inputs

    def _jam_ratio(self, speed_setpoint: float) -> float | None:
        """Measured over expected current while the belt is too slow for its command, else 0.

        A stopped belt has no expected current, so it can't be judged.
        """
        speed = self.values[SensorKind.BELT_SPEED]
        current = self.values[SensorKind.MOTOR_CURRENT]
        if speed is None or current is None or not self.model.value:
            return None
        commanded = speed_setpoint * (self.asset.nominal_belt_speed_m_s or 0.0)
        slow = speed < self.policy.jam.speed_below_ratio * commanded
        return current / self.model.value if slow else 0.0

    # --- Conclusions ---

    @property
    def readings_valid(self) -> bool:
        return all(v is not None for v in self.values.values())

    @property
    def health(self) -> Health:
        active = {r.spec.severity for r in self.rules.values() if r.active}
        losing = any(r.active for r in self.rules.values() if r.spec.kind is AlertKind.SIGNAL_LOSS)
        if Severity.CRITICAL in active:
            return Health.CRITICAL
        if losing or not self.readings_valid:
            return Health.UNKNOWN
        if Severity.WARNING in active:
            return Health.WARNING
        return Health.ADVISORY if Severity.ADVISORY in active else Health.NORMAL

    @property
    def has_active_warning(self) -> bool:
        return any(r.active and r.spec.severity is Severity.WARNING for r in self.rules.values())

    def suspected(self, rule: Rule) -> FailureMode | None:
        """What this rule points to. Never more than a suspicion."""
        match rule.spec.kind:
            case AlertKind.RESIDUAL:
                return self.residual_policy.suspected
            case AlertKind.JAM:
                return FailureMode.CONVEYOR_JAM
            case AlertKind.SIGNAL_LOSS:
                return FailureMode.SENSOR_DROPOUT
            case AlertKind.LIMIT:
                return self._suspected_by_limit(rule)

    def _suspected_by_limit(self, rule: Rule) -> FailureMode | None:
        limit: LimitRule = next(
            r for k, r in self.limits.items() if self.asset.sensors[k] in rule.spec.sensor_ids
        )
        unusual = self.residual is not None and self.residual >= self.residual_policy.threshold
        if limit.suspect_needs_residual and not unusual:
            return None
        critical = rule.spec.severity is Severity.CRITICAL
        return limit.suspected_at_critical if critical else limit.suspected_at_warning

    # --- Commands from the twin ---

    def rebase(self) -> None:
        """Restart the model from the next valid reading, after a repair made it healthy again."""
        self._rebase = True

    def release_latches(self) -> list[Transition]:
        released = [r for r in self.rules.values() if r.active and r.spec.latched]
        for rule in released:
            rule.reset()
        return [Transition(rule, False) for rule in released]


def _expected_model(asset: AssetKnowledge, knowledge: TwinKnowledge) -> ExpectedModel:
    match asset.type:
        case AssetType.CNC:
            return ExpectedCncTemperature(knowledge.cnc, knowledge.ambient_c)
        case AssetType.ROBOT:
            return ExpectedRobotTemperature(knowledge.robot, knowledge.ambient_c)
        case AssetType.CONVEYOR:
            return ExpectedConveyorCurrent(knowledge.conveyor)
