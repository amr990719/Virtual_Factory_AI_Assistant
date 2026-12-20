"""Debounce, hysteresis, latching, lost signals and interlocks, with exact hand-made readings."""

import pytest

from factory.domain.commands import (
    DispatchEngineer,
    SetCoolantBoost,
    SetSpeed,
    StartAsset,
    StopAsset,
)
from factory.domain.config import FactoryConfig
from factory.domain.enums import (
    EngineerPhase,
    FailureMode,
    MaintenanceEventType,
    OperatingState,
    Quality,
)
from factory.domain.events import (
    AlertRaised,
    Basis,
    CommandRejected,
    EpisodeOpened,
    Health,
    Priority,
    RestartEvaluated,
    RuleEvaluated,
    Severity,
)
from factory.domain.observation import MaintenanceEvent
from support.bench import TwinBench
from support.helpers import changed

CNC = "CNC-01"
TEMP = "CNC-01-TEMP"


@pytest.fixture
def bench(config: FactoryConfig) -> TwinBench:
    bench = TwinBench(config)
    bench.step(30)
    assert not bench.commands and not bench.events
    return bench


def health(bench: TwinBench, asset_id: str = CNC) -> Health:
    assert bench.snapshot is not None
    return bench.snapshot.assets[asset_id].health


def trip(bench: TwinBench) -> None:
    bench.readings[TEMP] = 96.0
    bench.step(10)
    assert health(bench) is Health.CRITICAL


def report(
    bench: TwinBench, kind: MaintenanceEventType, *modes: FailureMode, order: str = "WO-0001"
) -> None:
    bench.maintenance = [MaintenanceEvent(kind, float(bench.time), order, "ENG-AHMED", CNC, modes)]
    bench.step()


def repair(bench: TwinBench, mode: FailureMode = FailureMode.COOLING_FAILURE) -> None:
    report(bench, MaintenanceEventType.INSPECTION_FINDING, mode)
    report(bench, MaintenanceEventType.REPAIR_COMPLETED, mode)


# --- Debounce and hysteresis ---


def test_a_warning_needs_five_uninterrupted_seconds(bench: TwinBench) -> None:
    bench.readings[TEMP] = 86.0
    bench.step(5)  # held for 4 s so far: the first sample starts the hold
    bench.readings[TEMP] = 84.9
    bench.step()
    bench.readings[TEMP] = 86.0
    bench.step(5)
    assert not bench.sent(SetSpeed)
    bench.step()
    assert health(bench) is Health.WARNING
    assert bench.sent(SetSpeed, CNC) == bench.sent(SetCoolantBoost, CNC) == [bench.time]


def test_a_warning_clears_only_below_80_for_ten_seconds(bench: TwinBench) -> None:
    bench.readings[TEMP] = 86.0
    bench.step(6)
    for value, seconds in ((81.0, 60), (79.0, 10), (80.0, 1), (79.0, 10)):
        bench.readings[TEMP] = value
        bench.step(seconds)
        assert health(bench) is Health.WARNING, value
    bench.step()
    assert health(bench) is not Health.WARNING


def test_an_alert_is_raised_once_while_its_condition_lasts(bench: TwinBench) -> None:
    bench.readings[TEMP] = 88.0
    bench.step(200)
    rules = [a.alert.rule_id for a in bench.payloads(AlertRaised)]
    assert sorted(rules) == ["CNC-01:residual", "CNC-01:temperature:warning"]


def test_rule_evaluations_record_the_triggering_measurement(bench: TwinBench) -> None:
    bench.readings[TEMP] = 86.5
    bench.step(6)
    (rule,) = bench.payloads(RuleEvaluated)
    assert (rule.rule_id, rule.triggered, rule.value) == ("CNC-01:temperature:warning", True, 86.5)
    assert (rule.threshold, rule.held_s, rule.sensor_ids) == (85.0, 5.0, (TEMP,))


# --- Expected behaviour ---


def test_the_residual_advisory_is_inferred_and_comes_below_every_limit(bench: TwinBench) -> None:
    bench.readings[TEMP] = 71.0  # far below 85 °C, but 6 °C more than a healthy machine
    bench.step(20)
    assert health(bench) is Health.NORMAL
    bench.step()
    assert health(bench) is Health.ADVISORY
    (raised,) = bench.payloads(AlertRaised)
    assert raised.alert.basis is Basis.INFERRED
    assert raised.alert.severity is Severity.ADVISORY
    assert raised.alert.suspected is FailureMode.COOLING_DEGRADED
    assert raised.alert.expected == pytest.approx(65.0, abs=0.1)
    assert not bench.commands  # an advisory alone changes nothing


def test_early_inspection_turns_an_advisory_into_a_visit(config: FactoryConfig) -> None:
    bench = TwinBench(config, early_inspection=True)
    bench.readings[TEMP] = 65.0
    bench.step(30)
    bench.readings[TEMP] = 71.0
    bench.step(21)
    assert bench.sent(DispatchEngineer) == [bench.time]
    assert not bench.sent(StopAsset)


def test_a_planned_visit_has_low_priority(config: FactoryConfig) -> None:
    bench = TwinBench(config, early_inspection=True)
    bench.step(30)
    bench.readings[TEMP] = 72.0
    bench.step(21)
    (order,) = bench.step().work_orders
    assert order.priority is Priority.LOW


def finish_visit(bench: TwinBench) -> None:
    """The engineer finds nothing and goes home."""
    report(bench, MaintenanceEventType.INSPECTION_FINDING)
    bench.step()
    report(bench, MaintenanceEventType.ENGINEER_RETURNED)
    bench.step()


@pytest.mark.parametrize(
    ("temperature", "wait_s", "priority"), [(72.0, 600, Priority.LOW), (88.0, 300, Priority.NORMAL)]
)
def test_an_alert_that_outlives_the_visit_gets_another(
    bench: TwinBench, temperature: float, wait_s: int, priority: Priority
) -> None:
    bench.readings[TEMP] = temperature
    bench.step(wait_s + 25)
    assert len(bench.sent(DispatchEngineer, CNC)) == 1
    finish_visit(bench)
    assert not bench.step().work_orders
    bench.step(wait_s - 10)
    assert len(bench.sent(DispatchEngineer, CNC)) == 1
    bench.step(20)
    assert len(bench.sent(DispatchEngineer, CNC)) == 2
    (order,) = bench.step().work_orders
    assert (order.work_order_id, order.priority) == ("WO-0001", priority)  # still one order


def test_a_warning_after_the_visit_joins_the_episode(bench: TwinBench) -> None:
    """The advisory is still open, so this is the same problem and the same work order."""
    bench.readings[TEMP] = 72.0
    bench.step(625)
    finish_visit(bench)
    bench.readings[TEMP] = 88.0
    bench.step(10)
    assert len(bench.sent(SetSpeed, CNC)) == 1
    bench.readings[TEMP] = 78.0  # derating helps: the warning clears, the cause remains
    bench.step(12)
    (order,) = bench.step().work_orders
    assert (order.work_order_id, order.priority) == ("WO-0001", Priority.LOW)
    assert len(bench.payloads(EpisodeOpened)) == 1


def test_a_lesser_alert_does_not_lower_the_priority(bench: TwinBench) -> None:
    trip(bench)
    bench.readings["CNC-01-VIB"] = None
    bench.step(10)
    (order,) = bench.step().work_orders
    assert order.priority is Priority.URGENT


def test_a_rejected_dispatch_is_tried_again(bench: TwinBench) -> None:
    bench.reject[DispatchEngineer] = "not now"
    trip(bench)
    bench.step(3)
    tries = len(bench.sent(DispatchEngineer, CNC))
    assert tries > 1
    bench.reject.clear()
    bench.step(10)
    assert len(bench.sent(DispatchEngineer, CNC)) == tries


def test_an_engineer_on_the_way_is_not_sent_elsewhere(bench: TwinBench) -> None:
    """Even if the frame still shows them at home."""
    trip(bench)
    bench.readings["CNC-02-TEMP"] = 96.0
    bench.step(20)
    assert health(bench, "CNC-02") is Health.CRITICAL
    assert len(bench.sent(DispatchEngineer)) == 1


def test_the_most_urgent_order_goes_first(bench: TwinBench) -> None:
    bench.set_engineer("ENG-AHMED", EngineerPhase.RETURNING)
    bench.readings["CNC-02-TEMP"] = 72.0
    bench.step(650)  # an old order with a low priority
    trip(bench)
    assert not bench.sent(DispatchEngineer)
    bench.set_engineer("ENG-AHMED", EngineerPhase.HOME)
    bench.step(3)
    assert bench.sent(DispatchEngineer) == bench.sent(DispatchEngineer, CNC) != []


def test_a_returned_signal_is_not_a_reason_to_stop(bench: TwinBench) -> None:
    bench.readings[TEMP] = None
    bench.step(118)
    bench.readings[TEMP] = 65.0
    bench.step(5)  # back, but not long enough to clear the alert
    bench.readings[TEMP] = None
    bench.step(100)
    assert not bench.sent(StopAsset)
    bench.step(21)
    assert bench.sent(StopAsset, CNC)


def test_old_and_flagged_readings_count_as_missing(bench: TwinBench) -> None:
    for quality, sampled_at in ((Quality.GOOD, 1.0), (Quality.STALE, None)):
        bench.step(20)
        assert health(bench) is Health.NORMAL
        bench.override[TEMP] = (quality, sampled_at)
        bench.step(3)
        assert health(bench) is Health.UNKNOWN
        bench.override.clear()


def test_a_trip_stays_critical_when_the_signal_is_lost(bench: TwinBench) -> None:
    trip(bench)
    bench.readings[TEMP] = None
    bench.step(10)
    assert health(bench) is Health.CRITICAL


def test_a_lasting_advisory_gets_a_planned_inspection(bench: TwinBench) -> None:
    """A machine that runs slowly may never reach the warning limit, however bad its cooling."""
    bench.readings[TEMP] = 72.0
    bench.step(20 + 600)
    assert not bench.sent(DispatchEngineer)
    bench.step()
    assert bench.sent(DispatchEngineer, CNC) == [bench.time]
    assert not bench.sent(StopAsset)


def test_a_lasting_warning_gets_a_planned_inspection(bench: TwinBench) -> None:
    bench.readings[TEMP] = 88.0  # derating doesn't help
    bench.step(5 + 300)
    assert not bench.sent(DispatchEngineer)
    bench.step()
    assert bench.sent(DispatchEngineer, CNC) == [bench.time]


def test_an_unexplained_warning_names_no_cause(bench: TwinBench) -> None:
    """Hot, but exactly as hot as the model expects: that is not a cooling fault."""
    monitor = bench.twin.monitors[CNC]
    monitor.model.value = 86.0
    bench.readings[TEMP] = 86.0
    for _ in range(6):
        monitor.model.value = 86.0
        bench.step()
    (raised,) = bench.payloads(AlertRaised)
    assert raised.alert.severity is Severity.WARNING
    assert raised.alert.suspected is None


def test_a_hot_robot_is_noticed_too(bench: TwinBench) -> None:
    bench.readings["ROBOT-02-TEMP"] = 60.0
    bench.step(25)
    assert health(bench, "ROBOT-02") is Health.ADVISORY
    bench.readings["ROBOT-02-TEMP"] = 82.0
    bench.step(10)
    assert health(bench, "ROBOT-02") is Health.CRITICAL
    assert bench.sent(StopAsset, "ROBOT-02")


# --- Trips ---


@pytest.mark.parametrize(("sensor", "value"), [(TEMP, 95.0), ("CNC-01-VIB", 7.1)])
def test_a_critical_limit_stops_the_asset_and_latches(
    bench: TwinBench, sensor: str, value: float
) -> None:
    nominal = bench.readings[sensor]
    bench.readings[sensor] = value
    bench.step(5)
    assert not bench.sent(StopAsset)
    bench.step()
    assert bench.sent(StopAsset, CNC) == [bench.time]
    bench.readings[sensor] = nominal
    bench.step(500)
    assert health(bench) is Health.CRITICAL
    assert not bench.sent(StartAsset)


def test_cooling_down_never_authorises_an_unrepaired_restart(bench: TwinBench) -> None:
    trip(bench)
    bench.readings[TEMP] = 30.0
    bench.step(2000)
    assert not bench.sent(StartAsset)
    assert bench.payloads(RestartEvaluated)[-1].checks == {
        "repair_complete": False,
        "readings_valid": True,
        "cooled_down": True,
        "no_active_warning": True,
        "engineer_clear": True,
        "not_locked_out": True,
        "no_manual_stop": True,
    }


def test_restart_needs_fifteen_seconds_below_75(bench: TwinBench) -> None:
    trip(bench)
    repair(bench)
    bench.readings[TEMP] = 75.0
    bench.step(60)
    bench.readings[TEMP] = 74.9
    bench.step(15)
    assert not bench.sent(StartAsset)
    bench.step()
    assert bench.sent(StartAsset, CNC) == [bench.time]
    bench.step()
    assert health(bench) is not Health.CRITICAL  # the restart released the latch


@pytest.mark.parametrize(
    "blocker", ["not_locked_out", "engineer_clear", "readings_valid", "no_active_warning"]
)
def test_each_interlock_blocks_the_restart(bench: TwinBench, blocker: str) -> None:
    trip(bench)
    bench.readings[TEMP] = 60.0
    bench.step(30)
    if blocker == "not_locked_out":
        bench.set_state(CNC, OperatingState.MAINTENANCE)
    elif blocker == "engineer_clear":
        bench.set_engineer("ENG-AHMED", EngineerPhase.REPAIRING, CNC)
    elif blocker == "readings_valid":
        bench.readings["CNC-01-VIB"] = None
    else:
        bench.readings["CNC-01-VIB"] = None
        bench.step(10)
        bench.readings["CNC-01-VIB"] = 0.8
        bench.step()
    repair(bench)
    assert not bench.sent(StartAsset)
    last = bench.payloads(RestartEvaluated)[-1]
    assert not last.allowed
    assert not last.checks[blocker]

    bench.set_state(CNC, OperatingState.STOPPED)
    bench.set_engineer("ENG-AHMED", EngineerPhase.HOME)
    bench.readings["CNC-01-VIB"] = 0.8
    bench.step(30)
    assert bench.sent(StartAsset, CNC)


def test_a_rejected_start_is_reported_and_tried_again(bench: TwinBench) -> None:
    trip(bench)
    bench.readings[TEMP] = 60.0
    bench.step(30)
    bench.reject[StartAsset] = "locked out"
    repair(bench)
    bench.step(3)
    assert len(bench.payloads(CommandRejected)) >= 2
    assert health(bench) is Health.CRITICAL
    del bench.reject[StartAsset]
    bench.step(3)
    assert health(bench) is Health.NORMAL


# --- Lost signals ---


def test_a_missing_reading_is_never_shown_as_healthy(bench: TwinBench) -> None:
    bench.readings[TEMP] = None
    bench.step()
    assert health(bench) is Health.UNKNOWN  # at once, before any debounce
    assert not bench.commands
    bench.readings[TEMP] = 65.0
    bench.step()
    assert health(bench) is Health.NORMAL
    assert not bench.payloads(AlertRaised)


def test_lost_signal_policy_derates_then_stops(bench: TwinBench) -> None:
    lost_at = bench.time
    bench.readings[TEMP] = None
    bench.step(5)
    assert bench.sent(SetSpeed, CNC) == bench.sent(DispatchEngineer, CNC) == [lost_at + 5]
    assert not bench.sent(StopAsset)
    bench.step(130)
    assert bench.sent(StopAsset, CNC) == [lost_at + 120]
    assert health(bench) is Health.UNKNOWN


def test_missing_data_neither_raises_nor_clears_a_limit(bench: TwinBench) -> None:
    bench.readings[TEMP] = 86.0
    bench.step(4)
    bench.readings[TEMP] = None
    bench.step(3)
    bench.readings[TEMP] = 86.0
    bench.step(5)
    assert not bench.payloads(AlertRaised)
    bench.step()
    assert "CNC-01:temperature:warning" in {a.alert.rule_id for a in bench.payloads(AlertRaised)}
    bench.readings[TEMP] = None
    bench.step(20)
    assert bench.snapshot is not None
    assert "CNC-01:temperature:warning" in {a.rule_id for a in bench.snapshot.alerts}


# --- Jams ---


def test_a_jam_needs_both_a_slow_belt_and_a_high_current(bench: TwinBench) -> None:
    bench.readings["CONV-01-SPEED"] = 0.03
    bench.step(30)
    assert not bench.sent(StopAsset)
    bench.readings["CONV-01-SPEED"] = 0.6
    bench.readings["CONV-01-CURRENT"] = 5.4
    bench.step(30)
    assert not bench.sent(StopAsset)
    assert health(bench, "CONV-01") is Health.ADVISORY
    bench.readings["CONV-01-SPEED"] = 0.03
    bench.step(9)
    assert bench.sent(StopAsset, "CONV-01") == [bench.time]


def test_a_jam_cannot_be_confirmed_without_the_speed_sensor(bench: TwinBench) -> None:
    bench.readings["CONV-01-SPEED"] = None
    bench.readings["CONV-01-CURRENT"] = 5.4
    bench.step(60)
    assert health(bench, "CONV-01") is Health.UNKNOWN
    assert not bench.sent(StopAsset)


# --- Policy ---


@pytest.mark.parametrize(
    "change",
    [
        {
            "twin__limits__ROBOT": [
                {
                    "kind": "vibration",
                    "warning": 2,
                    "warning_hold_s": 1,
                    "clear": 1,
                    "clear_hold_s": 1,
                    "critical": 3,
                    "critical_hold_s": 1,
                    "restart_below": 1,
                    "restart_hold_s": 1,
                }
            ]
        },
        {"twin__residuals__CNC__clear": 6.0},
        {"twin__residuals__CNC__suspected": "CONVEYOR_JAM"},
        {"twin__mitigation__coolant_boost": 1.5},
        {"twin__signal_loss__stop_after_s": 2.0},
        {"twin__maintenance__default_skills": {"CNC": "cnc", "ROBOT": "robotics"}},
    ],
)
def test_an_inconsistent_policy_is_rejected(
    config: FactoryConfig, change: dict[str, object]
) -> None:
    with pytest.raises(ValueError):
        changed(config, **change)
