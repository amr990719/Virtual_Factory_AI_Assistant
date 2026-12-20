"""Engineers' physical work in the plant. Who to send, and when, is the twin's job (Milestone 2)."""

import pytest

from factory.domain.commands import (
    AuthorizeRepair,
    Command,
    DispatchEngineer,
    ReleaseEngineer,
    SetCoolantBoost,
    SetSpeed,
    StartAsset,
    StopAsset,
)
from factory.domain.config import FactoryConfig
from factory.domain.enums import (
    AckStatus,
    EngineerPhase,
    FailureMode,
    MaintenanceEventType,
    OperatingState,
)
from factory.domain.observation import MaintenanceEvent, ObservationFrame
from factory.plant.plant import Plant
from factory.plant.stations import CncMachine

E = MaintenanceEventType


class Bench:
    """Steps a plant and collects what it reports."""

    def __init__(self, config: FactoryConfig, scenario: str = "cooling_failure") -> None:
        self.plant = Plant(config, config.scenarios[scenario])
        self.events: list[MaintenanceEvent] = []
        self.frame: ObservationFrame = self.plant.step()

    def step(self, *commands: Command) -> ObservationFrame:
        self.frame = self.plant.step(commands)
        self.events += self.frame.maintenance_events
        return self.frame

    def run_until(self, event: MaintenanceEventType, work_order: str = "WO-1") -> MaintenanceEvent:
        for _ in range(1000):
            for seen in self.events:
                if seen.event_type is event and seen.work_order_id == work_order:
                    return seen
            self.step()
        raise AssertionError(f"{event} never happened")

    def reason(self, command: Command) -> str | None:
        (ack,) = self.step(command).acks
        assert (ack.status is AckStatus.REJECTED) == (ack.reason is not None)
        return ack.reason

    def wait(self, seconds: int) -> None:
        for _ in range(seconds):
            self.step()


def cnc(bench: Bench, asset_id: str = "CNC-01") -> CncMachine:
    machine = bench.plant.stations[asset_id]
    assert isinstance(machine, CncMachine)
    return machine


def test_travel_time_comes_from_the_floor_plan(config: FactoryConfig) -> None:
    bench = Bench(config)
    bench.step(DispatchEngineer("d", "WO-1", "ENG-AHMED", "CNC-01"))
    start = bench.run_until(E.ENGINEER_DISPATCHED)
    arrived = bench.run_until(E.ENGINEER_ARRIVED)
    # (8, 12) → (8, 8) → (1, 8) → (1, 6): 4 + 7 + 2 = 13 m at 1.3 m/s
    assert arrived.occurred_at - start.occurred_at == pytest.approx(10.0)
    ahmed = bench.frame.engineers["ENG-AHMED"]
    assert (ahmed.x, ahmed.y) == (1.0, 6.0)


def test_engineer_position_moves_continuously_at_walking_speed(config: FactoryConfig) -> None:
    bench = Bench(config)
    bench.step(DispatchEngineer("d", "WO-1", "ENG-SARA", "ROBOT-03"))
    limit = config.layout.walking_speed_m_s * 1.0 + 1e-6
    previous = bench.frame.engineers["ENG-SARA"]
    phases = set()
    for _ in range(40):
        current = bench.step().engineers["ENG-SARA"]
        assert abs(current.x - previous.x) + abs(current.y - previous.y) <= limit * 1.5
        phases.add(current.phase)
        previous = current
    assert {EngineerPhase.WALKING_TO_ASSET, EngineerPhase.INSPECTING} <= phases


def test_full_repair_restores_the_component_but_does_not_restart(config: FactoryConfig) -> None:
    bench = Bench(config)
    bench.wait(100)
    bench.step(StopAsset("s", "CNC-01"), DispatchEngineer("d", "WO-1", "ENG-AHMED", "CNC-01"))
    finding = bench.run_until(E.INSPECTION_FINDING)
    assert finding.failure_modes == (FailureMode.COOLING_FAILURE,)
    assert cnc(bench).cooling_efficiency == 0.1  # an inspection repairs nothing
    assert bench.reason(AuthorizeRepair("r", "WO-1", FailureMode.COOLING_FAILURE)) is None
    assert bench.frame.tags["CNC-01"].operating_state is OperatingState.MAINTENANCE
    assert "locked out" in (bench.reason(StartAsset("x", "CNC-01")) or "")

    started, completed = bench.run_until(E.REPAIR_STARTED), bench.run_until(E.REPAIR_COMPLETED)
    assert 90 <= completed.occurred_at - started.occurred_at <= 130
    assert cnc(bench).cooling_efficiency == 1.0
    assert bench.frame.tags["CNC-01"].operating_state is OperatingState.STOPPED
    bench.run_until(E.ENGINEER_RETURNED)
    assert bench.frame.engineers["ENG-AHMED"].phase is EngineerPhase.HOME


def test_a_cooled_machine_with_an_unrepaired_pump_overheats_again(config: FactoryConfig) -> None:
    """Cooling down is not a repair: the plant keeps the fault until someone fixes it."""
    bench = Bench(config)
    bench.wait(180)
    bench.step(StopAsset("s", "CNC-01"))
    bench.wait(300)
    assert cnc(bench).temperature_c < 75
    bench.step(StartAsset("x", "CNC-01"))
    bench.wait(300)
    assert cnc(bench).temperature_c > 95


def test_repairing_the_wrong_component_does_not_clear_the_fault(config: FactoryConfig) -> None:
    bench = Bench(config)
    bench.wait(100)
    bench.step(StopAsset("s", "CNC-01"), DispatchEngineer("d", "WO-1", "ENG-AHMED", "CNC-01"))
    bench.run_until(E.INSPECTION_FINDING)
    assert bench.reason(AuthorizeRepair("r", "WO-1", FailureMode.BEARING_WEAR)) is None
    bench.run_until(E.REPAIR_COMPLETED)
    assert cnc(bench).cooling_efficiency == 0.1
    assert [f.failure_mode for f in bench.plant.faults.active] == [FailureMode.COOLING_FAILURE]


def test_an_engineer_does_one_job_at_a_time(config: FactoryConfig) -> None:
    bench = Bench(config, "nominal_baseline")
    bench.step(
        DispatchEngineer("a", "WO-1", "ENG-AHMED", "CNC-01"),
        DispatchEngineer("b", "WO-2", "ENG-AHMED", "CNC-02"),
        DispatchEngineer("c", "WO-3", "ENG-OMAR", "CNC-04"),
    )
    bench.run_until(E.INSPECTION_FINDING)
    assert {e.work_order_id for e in bench.events} == {"WO-1", "WO-3"}  # Omar works in parallel
    bench.step(ReleaseEngineer("r", "WO-1"))
    home = bench.run_until(E.ENGINEER_RETURNED)
    second = bench.run_until(E.ENGINEER_DISPATCHED, "WO-2")
    assert second.occurred_at >= home.occurred_at


def test_inspection_without_a_fault_finds_nothing(config: FactoryConfig) -> None:
    bench = Bench(config, "nominal_baseline")
    bench.step(DispatchEngineer("a", "WO-1", "ENG-AHMED", "CNC-01"))
    assert bench.run_until(E.INSPECTION_FINDING).failure_modes == ()


def test_worn_bearing_and_lost_sensor_are_found_and_repaired(config: FactoryConfig) -> None:
    for scenario, engineer, asset, mode in (
        ("bearing_wear", "ENG-AHMED", "CNC-03", FailureMode.BEARING_WEAR),
        ("sensor_dropout", "ENG-SARA", "CNC-02", FailureMode.SENSOR_DROPOUT),
    ):
        bench = Bench(config, scenario)
        bench.wait(250)
        bench.step(StopAsset("s", asset), DispatchEngineer("d", "WO-1", engineer, asset))
        assert bench.run_until(E.INSPECTION_FINDING).failure_modes == (mode,)
        bench.step(AuthorizeRepair("r", "WO-1", mode))
        bench.run_until(E.REPAIR_COMPLETED)
        bench.step()
        assert not bench.plant.faults.active
        assert cnc(bench, asset).bearing_wear < 0.01
        assert bench.frame.readings["CNC-02-TEMP"].value is not None


def test_invalid_commands_are_rejected_with_a_reason(config: FactoryConfig) -> None:
    bench = Bench(config, "nominal_baseline")
    for command, text in (
        (StopAsset("1", "CNC-99"), "unknown asset"),
        (SetSpeed("2", "CNC-01", 3.0), "speed ratio must be between"),
        (SetCoolantBoost("3", "CONV-01", 1.2), "no coolant system"),
        (SetCoolantBoost("4", "CNC-01", 9.0), "unsupported coolant boost"),
        (DispatchEngineer("5", "WO-1", "ENG-NOBODY", "CNC-01"), "unknown engineer"),
        (DispatchEngineer("6", "WO-1", "ENG-AHMED", "CNC-99"), "unknown asset"),
        (AuthorizeRepair("7", "WO-1", FailureMode.BEARING_WEAR), "nobody is waiting"),
        (ReleaseEngineer("8", "WO-1"), "nobody is waiting"),
    ):
        assert text in (bench.reason(command) or ""), command

    bench.step(DispatchEngineer("9", "WO-1", "ENG-AHMED", "CNC-01"))
    duplicate = DispatchEngineer("10", "WO-1", "ENG-OMAR", "CNC-01")
    assert "already has an engineer" in (bench.reason(duplicate) or "")
    bench.run_until(E.INSPECTION_FINDING)
    running = AuthorizeRepair("11", "WO-1", FailureMode.BEARING_WEAR)
    assert "must be stopped" in (bench.reason(running) or "")


def test_a_repair_needs_the_right_skill(config: FactoryConfig) -> None:
    bench = Bench(config)
    bench.wait(100)
    bench.step(StopAsset("s", "CNC-01"), DispatchEngineer("d", "WO-1", "ENG-SARA", "CNC-01"))
    bench.run_until(E.INSPECTION_FINDING)
    repair = AuthorizeRepair("r", "WO-1", FailureMode.COOLING_FAILURE)
    assert "lacks the skill cooling" in (bench.reason(repair) or "")
    assert bench.frame.tags["CNC-01"].operating_state is OperatingState.STOPPED
