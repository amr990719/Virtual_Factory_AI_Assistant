"""The shipped scenarios in closed loop, with the real plant and the real twin."""

import pytest

from factory.domain.commands import (
    AssetCommand,
    CommandOrigin,
    SetCoolantBoost,
    SetSpeed,
    StartAsset,
    StopAsset,
)
from factory.domain.config import FactoryConfig, FaultInjection
from factory.domain.enums import AckStatus, FailureMode, MaintenanceEventType, OperatingState
from factory.domain.events import (
    AlertRaised,
    ControlDecision,
    EpisodeClosed,
    Health,
    Priority,
    WorkOrderChanged,
    WorkOrderStatus,
)
from factory.domain.observation import ObservationFrame
from support.helpers import assert_parts_conserved, changed
from support.story import Story

FAULT_AT = 60.0
# The scenario's own seed, plus others to show that the targets don't hang on one lucky seed.
SEEDS = [1001, 1, 2, 3, 4, 5]


def decision_times(story: Story, action: str) -> list[float]:
    return [t for t, _, d in story.of(ControlDecision) if d.action == action]


def maintenance_time(story: Story, kind: MaintenanceEventType) -> float:
    (time,) = [e.occurred_at for e in story.maintenance if e.event_type is kind]
    return time


@pytest.mark.parametrize("seed", SEEDS)
def test_cooling_failure_meets_every_calibration_target(config: FactoryConfig, seed: int) -> None:
    story = Story(config, "cooling_failure", seed).run(600)
    alerts = story.alert_times("CNC-01")
    advisory, warning = alerts["residual"], alerts["temperature:warning"]
    tripped = alerts["temperature:critical"]
    repaired = maintenance_time(story, MaintenanceEventType.REPAIR_COMPLETED)
    (restarted,) = decision_times(story, "StartAsset")
    below_75 = next(t for t in range(int(tripped), 600) if story.reading(t, "CNC-01-TEMP") < 75)
    assert 20 <= advisory - FAULT_AT <= 60
    assert 60 <= warning - FAULT_AT <= 120
    assert 120 <= tripped - warning <= 240
    assert below_75 < repaired <= restarted < 600
    assert story.records[-1].frame.tags["CNC-01"].operating_state is OperatingState.RUNNING

    # Cool for long enough, but not repaired: the restart stays blocked.
    waiting = [
        r.twin.assets["CNC-01"].restart_checks
        for r in story.records
        if r.twin and below_75 + 20 < r.frame.simulated_time < repaired
    ]
    assert len(waiting) > 20
    assert all(c and c["cooled_down"] and not c["repair_complete"] for c in waiting)


def test_cooling_failure_follows_the_documented_order(config: FactoryConfig) -> None:
    story = Story(config, "cooling_failure").run(600)
    alerts = story.alert_times("CNC-01")
    speeds = decision_times(story, "SetSpeed")
    boosts = decision_times(story, "SetCoolantBoost")
    orders = story.of(WorkOrderChanged)
    steps = [
        alerts["residual"],
        alerts["temperature:warning"],
        speeds[0],
        alerts["temperature:critical"],
        decision_times(story, "StopAsset")[0],
        orders[0][0],
        maintenance_time(story, MaintenanceEventType.ENGINEER_ARRIVED),
        maintenance_time(story, MaintenanceEventType.INSPECTION_FINDING),
        maintenance_time(story, MaintenanceEventType.REPAIR_STARTED),
        maintenance_time(story, MaintenanceEventType.REPAIR_COMPLETED),
        decision_times(story, "StartAsset")[0],
    ]
    assert steps == sorted(steps)
    assert speeds[0] == boosts[0] == alerts["temperature:warning"]
    assert orders[0][0] == alerts["temperature:critical"]
    assert len(story.work_order_ids()) == 1
    assert {e.correlation_id for e in story.events if e.event_type != "HealthChanged"} == {
        "EP-0001"
    }
    last = story.records[-1]
    assert last.twin is not None
    assert last.twin.assets["CNC-01"].health is Health.NORMAL
    assert not last.twin.alerts and not last.twin.work_orders
    tags = last.frame.tags["CNC-01"]
    assert (tags.speed_setpoint_ratio, tags.coolant_boost) == (1.0, 1.0)


def test_the_cause_is_only_suspected_until_the_inspection(config: FactoryConfig) -> None:
    story = Story(config, "cooling_failure").run(600)
    finding = maintenance_time(story, MaintenanceEventType.INSPECTION_FINDING)
    for time, _, payload in story.of(WorkOrderChanged):
        confirmed = payload.work_order.confirmed_causes
        assert confirmed == ((FailureMode.COOLING_FAILURE,) if time >= finding else ())
    assert all(p.alert.suspected for _, _, p in story.of(AlertRaised))


def test_degraded_cooling_recovers_without_a_trip(config: FactoryConfig) -> None:
    story = Story(config, "cooling_degraded").run(1200)
    alerts = story.alert_times("CNC-01")
    assert set(alerts) == {"residual", "temperature:warning"}
    created, _, first = story.of(WorkOrderChanged)[0]
    assert first.work_order.priority is Priority.LOW
    assert created > alerts["temperature:warning"]
    assert story.reading(created, "CNC-01-TEMP") < 80
    assert story.session.plant.assets["CNC-01"].health["COOLING_SYSTEM"] == 1.0  # type: ignore[index]
    assert story.of(EpisodeClosed)[-1][2].outcome == "restarted"


def test_early_inspection_avoids_the_trip_and_saves_downtime(config: FactoryConfig) -> None:
    reactive = Story(config, "cooling_failure").run(600)
    predictive = Story(config, "cooling_failure_predictive").run(600)
    assert "temperature:critical" in reactive.alert_times("CNC-01")
    assert "temperature:critical" not in predictive.alert_times("CNC-01")

    def downtime(story: Story) -> float:
        return story.records[-1].frame.tags["CNC-01"].downtime_s

    assert 0 < downtime(predictive) < downtime(reactive)


def test_bearing_wear_goes_from_warning_to_a_stop_and_repair(config: FactoryConfig) -> None:
    story = Story(config, "bearing_wear").run(1500)
    warning = story.alert_times("CNC-03")["vibration:warning"]
    (stopped,) = decision_times(story, "StopAsset")
    (restarted,) = decision_times(story, "StartAsset")
    assert FAULT_AT < warning < stopped < restarted
    (finding,) = [e for e in story.maintenance if e.event_type == "INSPECTION_FINDING"]
    assert finding.failure_modes == (FailureMode.BEARING_WEAR,)
    late = [story.reading(t, "CNC-03-VIB") for t in range(1400, 1500)]
    assert max(late) < 2.6


def test_a_fast_wearing_bearing_trips_on_vibration(config: FactoryConfig) -> None:
    """Fast enough to outrun the planned inspection, so the critical limit has to act."""
    fast = changed(config, failures__modes__BEARING_WEAR__effects__bearing_wear_rate_per_s=0.05)
    story = Story(fast, "bearing_wear").run(600)
    alerts = story.alert_times("CNC-03")
    assert alerts["vibration:critical"] in decision_times(story, "StopAsset")
    assert story.of(WorkOrderChanged)[-1][2].work_order.priority is Priority.URGENT
    assert decision_times(story, "StartAsset")


def test_conveyor_jam_recovers_with_every_part_accounted_for(config: FactoryConfig) -> None:
    story = Story(
        config, "conveyor_jam", each_step=lambda session, _: assert_parts_conserved(session.plant)
    ).run(900)
    (stopped,) = decision_times(story, "StopAsset")
    (restarted,) = decision_times(story, "StartAsset")
    assert 120 < stopped < 140
    before, during = (story.records[int(t) - 1].frame for t in (119, restarted))

    def queued(frame: ObservationFrame) -> int:
        return sum(frame.buffers[f"CNC-0{i}-OUT"].count for i in range(1, 6))

    assert queued(during) >= queued(before) + 5
    assert all(
        during.tags[f"ROBOT-0{i}"].operating_state is OperatingState.STARVED for i in range(1, 4)
    )
    end = story.records[-1].frame
    assert end.production.parts_finished > during.production.parts_finished + 50
    assert all(t.operating_state is not OperatingState.BLOCKED for t in end.tags.values())


def test_sensor_dropout_is_unknown_and_handled_conservatively(config: FactoryConfig) -> None:
    story = Story(config, "sensor_dropout").run(600)
    for record in story.records:
        if record.frame.readings["CNC-02-TEMP"].value is None:
            assert record.twin is not None
            assert record.twin.assets["CNC-02"].health is Health.UNKNOWN
    order = story.of(WorkOrderChanged)[-1][2].work_order
    assert (order.engineer_id, order.status) == ("ENG-SARA", WorkOrderStatus.COMPLETED)
    assert decision_times(story, "SetSpeed")[0] < decision_times(story, "StopAsset")[0]
    assert story.records[-1].frame.tags["CNC-02"].operating_state is OperatingState.RUNNING


def test_two_nominal_hours_raise_nothing(config: FactoryConfig) -> None:
    story = Story(config, "nominal_baseline").run(7200)
    assert story.events == []
    assert all(
        r.twin and {a.health for a in r.twin.assets.values()} == {Health.NORMAL}
        for r in story.records
    )


class TestOperator:
    def test_a_manual_start_must_pass_the_interlocks(self, config: FactoryConfig) -> None:
        story = Story(config, "cooling_failure").run(400)  # tripped, cool, not repaired
        assert story.reading(400, "CNC-01-TEMP") < 75
        story.session.submit(StartAsset("op-1", "CNC-01"))
        record = story.session.step()
        (command,) = record.commands
        assert (command.command_id, command.action) == ("op-1", "StartAsset")
        assert (command.origin, command.status) == (CommandOrigin.OPERATOR, AckStatus.REJECTED)
        assert "repair_complete" in (command.reason or "")
        assert record.frame.tags["CNC-01"].operating_state is OperatingState.MAINTENANCE

    def test_a_manually_stopped_asset_waits_for_the_operator(self, config: FactoryConfig) -> None:
        story = Story(config, "nominal_baseline").run(10)
        story.session.submit(StopAsset("op-1", "CNC-04"))
        story.run(11)
        (command,) = story.records[-1].commands
        assert (command.action, command.asset_id) == ("StopAsset", "CNC-04")
        assert (command.status, command.reason) == (AckStatus.APPLIED, None)
        story.run(300)
        assert story.records[-1].frame.tags["CNC-04"].operating_state is OperatingState.STOPPED
        story.session.submit(StartAsset("op-2", "CNC-04"))
        story.run(302)
        assert story.records[-1].frame.tags["CNC-04"].operating_state is OperatingState.RUNNING
        assert not story.of(AlertRaised)

    def test_the_twin_repairs_but_does_not_restart_a_manually_stopped_asset(
        self, config: FactoryConfig
    ) -> None:
        story = Story(config, "cooling_failure").run(200)  # derated
        story.session.submit(StopAsset("op-1", "CNC-01"))
        story.run(1000)
        assert story.of(WorkOrderChanged)[-1][2].work_order.status is WorkOrderStatus.COMPLETED
        assert story.records[-1].frame.tags["CNC-01"].operating_state is OperatingState.STOPPED
        story.session.submit(StartAsset("op-2", "CNC-01"))
        story.run(1005)
        tags = story.records[-1].frame.tags["CNC-01"]
        assert tags.operating_state is OperatingState.RUNNING
        assert (tags.speed_setpoint_ratio, tags.coolant_boost) == (1.0, 1.0)
        assert story.of(EpisodeClosed)[-1][2].outcome == "restarted by an operator"

    def test_a_stop_holds_even_in_the_step_of_the_restart(self, config: FactoryConfig) -> None:
        story = Story(config, "cooling_failure")
        while not decision_times(story, "StartAsset"):
            story.run(story.session.simulated_time + 1)
        story.session.submit(StopAsset("op-1", "CNC-01"))  # the start is already on its way
        story.run(story.session.simulated_time + 300)
        assert story.records[-1].frame.tags["CNC-01"].operating_state is OperatingState.STOPPED
        story.session.submit(StartAsset("op-2", "CNC-01"))
        story.run(story.session.simulated_time + 2)
        assert story.records[-1].frame.tags["CNC-01"].operating_state is OperatingState.RUNNING

    def test_a_stop_before_the_first_step_is_remembered(self, config: FactoryConfig) -> None:
        story = Story(config, "sensor_dropout")
        story.session.submit(StopAsset("op-1", "CNC-02"))
        story.run(600)
        assert story.of(WorkOrderChanged)[-1][2].work_order.status is WorkOrderStatus.COMPLETED
        assert story.records[-1].frame.tags["CNC-02"].operating_state is OperatingState.STOPPED

    def test_the_operators_settings_survive_an_episode(self, config: FactoryConfig) -> None:
        story = Story(config, "cooling_failure").run(5)
        story.session.submit(SetSpeed("op-1", "CNC-01", 0.9))
        story.session.submit(SetCoolantBoost("op-2", "CNC-01", 1.2))
        story.run(700)
        assert "SetSpeed" in {d.action for _, _, d in story.of(ControlDecision)}
        tags = story.records[-1].frame.tags["CNC-01"]
        assert tags.operating_state is OperatingState.RUNNING
        assert (tags.speed_setpoint_ratio, tags.coolant_boost) == (0.9, 1.2)

    def test_derating_never_speeds_a_machine_up(self, config: FactoryConfig) -> None:
        story = Story(config, "sensor_dropout")
        while not decision_times(story, "SetSpeed"):
            story.run(story.session.simulated_time + 1)
        story.session.submit(SetSpeed("op-1", "CNC-02", 0.4))  # the same step as the derating
        story.run(story.session.simulated_time + 5)
        assert story.records[-1].frame.tags["CNC-02"].speed_setpoint_ratio == 0.4
        story.run(600)
        assert story.records[-1].frame.tags["CNC-02"].speed_setpoint_ratio == 0.4

    def test_a_slow_machine_is_not_sped_up_by_the_derating(self, config: FactoryConfig) -> None:
        story = Story(config, "sensor_dropout")
        story.session.submit(SetSpeed("op-1", "CNC-02", 0.4))
        story.run(80)
        assert decision_times(story, "SetSpeed")
        assert {r.frame.tags["CNC-02"].speed_setpoint_ratio for r in story.records} == {0.4}

    @pytest.mark.parametrize(
        "command",
        [SetSpeed("op-1", "CNC-01", 0.8), SetCoolantBoost("op-1", "CNC-01", 1.0)],
        ids=["speed", "boost"],
    )
    def test_the_derating_cannot_be_undone(
        self, config: FactoryConfig, command: AssetCommand
    ) -> None:
        story = Story(config, "cooling_failure").run(200)
        story.session.submit(command)
        record = story.session.step()
        assert record.commands[0].status is AckStatus.REJECTED
        tags = record.frame.tags["CNC-01"]
        assert (tags.speed_setpoint_ratio, tags.coolant_boost) == (0.7, 1.2)


def test_a_step_records_every_command_and_what_became_of_it(config: FactoryConfig) -> None:
    story = Story(config, "nominal_baseline").run(5)
    fault = FaultInjection(at_s=0, failure_mode=FailureMode.COOLING_FAILURE, asset_id="CNC-01")
    story.session.submit_fault("demo-1", fault)
    story.session.submit(SetSpeed("op-1", "CNC-02", 99.0))
    assert [c.command_id for c in story.session.queued_commands] == ["op-1", "demo-1"]
    story.run(6)
    by_id = {c.command_id: c for c in story.records[-1].commands}
    assert by_id["demo-1"].origin is CommandOrigin.DEMO
    assert by_id["demo-1"].parameters["failure_mode"] == "COOLING_FAILURE"
    assert by_id["op-1"].status is AckStatus.REJECTED
    assert by_id["op-1"].parameters == {"speed_ratio": 99.0}
    assert not story.session.queued_commands
    story.run(300)
    sent = [c for r in story.records for c in r.commands if c.origin is CommandOrigin.TWIN]
    assert {"SetSpeed", "SetCoolantBoost", "StopAsset", "DispatchEngineer"} <= {
        c.action for c in sent
    }


def test_a_fault_that_makes_no_sense_is_refused(config: FactoryConfig) -> None:
    session = Story(config, "nominal_baseline").session
    fault = FaultInjection(at_s=0, failure_mode=FailureMode.CONVEYOR_JAM, asset_id="CNC-01")
    with pytest.raises(ValueError, match="CNC-01"):
        session.submit_fault("demo-1", fault)


def test_a_planned_stop_names_the_alert_behind_it(config: FactoryConfig) -> None:
    story = Story(config, "bearing_wear").run(400)
    (stop,) = [d for _, _, d in story.of(ControlDecision) if d.action == "StopAsset"]
    (alert,) = [p.alert for _, _, p in story.of(AlertRaised)]
    assert stop.alert_id == alert.alert_id
