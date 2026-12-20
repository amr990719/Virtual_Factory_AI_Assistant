"""Work orders: who goes, when, and for what."""

import random

import pytest

from factory.domain.commands import CommandOrigin, SetSpeed, StartAsset, StopAsset
from factory.domain.config import FactoryConfig, FaultInjection
from factory.domain.enums import AckStatus, FailureMode, MaintenanceEventType, OperatingState
from factory.domain.events import (
    EpisodeClosed,
    EpisodeOpened,
    Health,
    WorkOrderChanged,
    WorkOrderStatus,
    WorkOrderView,
)
from factory.runtime.session import SimulationSession, StepRecord
from support.helpers import assert_parts_conserved, changed
from support.story import Story


def inject(story: Story, mode: FailureMode, asset_id: str, sensor_id: str | None = None) -> None:
    story.session.plant.inject_fault(
        FaultInjection(at_s=0, failure_mode=mode, asset_id=asset_id, sensor_id=sensor_id)
    )


def final_orders(story: Story) -> dict[str, WorkOrderView]:
    return {p.work_order.work_order_id: p.work_order for _, _, p in story.of(WorkOrderChanged)}


@pytest.mark.parametrize(
    ("asset_id", "engineer_id"), [("CNC-01", "ENG-AHMED"), ("CNC-04", "ENG-OMAR")]
)
def test_the_responsible_engineer_is_preferred(
    config: FactoryConfig, asset_id: str, engineer_id: str
) -> None:
    """Both engineers can repair a bearing."""
    story = Story(config, "nominal_baseline").run(10)
    inject(story, FailureMode.BEARING_WEAR, asset_id)
    story.run(800)
    (order,) = final_orders(story).values()
    assert order.engineer_id == engineer_id


def test_someone_with_the_skill_goes_when_the_responsible_engineer_lacks_it(
    config: FactoryConfig,
) -> None:
    story = Story(config, "nominal_baseline").run(10)
    inject(story, FailureMode.COOLING_FAILURE, "CNC-04")  # Omar is responsible but can't do it
    story.run(700)
    (order,) = final_orders(story).values()
    assert order.engineer_id == "ENG-AHMED"
    assert order.status is WorkOrderStatus.COMPLETED


def test_orders_queue_for_the_only_engineer_with_the_skill(config: FactoryConfig) -> None:
    story = Story(config, "nominal_baseline").run(10)
    inject(story, FailureMode.COOLING_FAILURE, "CNC-01")
    inject(story, FailureMode.COOLING_FAILURE, "CNC-04")
    story.run(1300)
    orders = final_orders(story)
    assert len(orders) == 2
    assert {o.engineer_id for o in orders.values()} == {"ENG-AHMED"}
    assert {o.status for o in orders.values()} == {WorkOrderStatus.COMPLETED}
    kinds = (MaintenanceEventType.ENGINEER_DISPATCHED, MaintenanceEventType.ENGINEER_RETURNED)
    visits = [e.event_type for e in story.maintenance if e.event_type in kinds]
    assert visits == [*kinds, *kinds]  # one job at a time


def test_two_causes_on_one_machine_share_one_order_and_need_two_engineers(
    config: FactoryConfig,
) -> None:
    story = Story(config, "cooling_failure").run(150)
    inject(story, FailureMode.SENSOR_DROPOUT, "CNC-01", "CNC-01-VIB")
    story.run(1200)
    (order,) = final_orders(story).values()
    assert order.status is WorkOrderStatus.COMPLETED
    assert set(order.repaired_causes) == {FailureMode.COOLING_FAILURE, FailureMode.SENSOR_DROPOUT}
    arrivals = {
        e.engineer_id
        for e in story.maintenance
        if e.event_type is MaintenanceEventType.ENGINEER_ARRIVED
    }
    assert arrivals == {"ENG-AHMED", "ENG-SARA"}
    assert len(story.of(EpisodeOpened)) == 1
    assert story.records[-1].frame.tags["CNC-01"].operating_state is OperatingState.RUNNING


@pytest.mark.parametrize("sensor_id", ["CNC-01-TEMP", "CNC-01-VIB"])
@pytest.mark.parametrize("after_s", [2, 20, 60, 95])
def test_a_sensor_lost_during_the_repair_is_repaired_too(
    config: FactoryConfig, sensor_id: str, after_s: int
) -> None:
    """The inspection came too early to find it, and nothing else would send anyone again."""
    story = Story(config, "cooling_failure")
    while not any(e.event_type is MaintenanceEventType.REPAIR_STARTED for e in story.maintenance):
        story.run(story.session.simulated_time + 1)
    story.run(story.session.simulated_time + after_s)
    inject(story, FailureMode.SENSOR_DROPOUT, "CNC-01", sensor_id)
    story.run(1200)
    assert not story.session.plant.faults.active
    orders = {p.work_order.work_order_id for _, _, p in story.of(WorkOrderChanged)}
    assert orders == set(final_orders(story)) and len(orders) == len(story.of(EpisodeOpened))
    assert {o.status for o in final_orders(story).values()} == {WorkOrderStatus.COMPLETED}
    arrived = MaintenanceEventType.ENGINEER_ARRIVED
    visits = [e.engineer_id for e in story.maintenance if e.event_type is arrived]
    assert visits == ["ENG-AHMED", "ENG-SARA"]  # the second visit is by an electrician
    assert story.records[-1].frame.tags["CNC-01"].operating_state is OperatingState.RUNNING


def test_a_belt_that_loses_its_speed_sensor_during_the_repair(config: FactoryConfig) -> None:
    story = Story(config, "conveyor_jam")
    while not any(e.event_type is MaintenanceEventType.REPAIR_STARTED for e in story.maintenance):
        story.run(story.session.simulated_time + 1)
    inject(story, FailureMode.SENSOR_DROPOUT, "CONV-01", "CONV-01-SPEED")
    story.run(600)
    assert not story.session.plant.faults.active
    finished = story.records[-1].frame.production.parts_finished
    story.run(900)
    assert story.records[-1].frame.production.parts_finished > finished + 25


def test_an_inspection_that_finds_nothing_ends_the_episode(config: FactoryConfig) -> None:
    story = Story(config, "sensor_dropout").run(70)  # an engineer is on the way
    story.session.plant.faults.repair("CNC-02", FailureMode.SENSOR_DROPOUT)  # heals by itself
    story.run(400)
    (order,) = final_orders(story).values()
    assert order.status is WorkOrderStatus.NO_FAULT_FOUND
    assert story.of(EpisodeClosed)[-1][2].outcome == "inspection found no fault"
    tags = story.records[-1].frame.tags["CNC-02"]
    assert (tags.operating_state, tags.speed_setpoint_ratio) == (OperatingState.RUNNING, 1.0)
    assert tags.downtime_s == 0


class Invariants:
    """Checked after every step of the soak tests."""

    def __init__(self) -> None:
        self.opened: dict[str, float] = {}
        self.orders: dict[str, set[str]] = {}
        self.completed = 0
        self.stopped_by_operator: set[str] = set()

    def __call__(self, session: SimulationSession, record: StepRecord) -> None:
        assert_parts_conserved(session.plant)
        assert record.twin is not None and session.twin is not None
        assert all(a.reason is None for a in record.frame.acks), record.frame.acks
        for event in record.events:
            match event.payload:
                case EpisodeOpened(episode_id):
                    self.opened[episode_id] = event.simulated_time
                case EpisodeClosed(episode_id):
                    del self.opened[episode_id]
                case WorkOrderChanged(order):
                    orders = self.orders.setdefault(order.episode_id, set())
                    orders.add(order.work_order_id)
                    assert len(orders) == 1, "two work orders for one episode"
                    self.completed += order.status is WorkOrderStatus.COMPLETED
        for command in record.commands:
            if command.origin is CommandOrigin.OPERATOR and command.status is AckStatus.APPLIED:
                assert command.asset_id is not None
                if command.action == "StopAsset":
                    self.stopped_by_operator.add(command.asset_id)
                if command.action == "StartAsset":
                    self.stopped_by_operator.discard(command.asset_id)
        for asset_id in self.stopped_by_operator:
            state = record.frame.tags[asset_id].operating_state
            assert state in (OperatingState.STOPPED, OperatingState.MAINTENANCE)
        for asset_id, view in record.twin.assets.items():
            readings = [r for r in record.frame.readings.values() if r.asset_id == asset_id]
            if any(r.value is None for r in readings):
                assert view.health in (Health.UNKNOWN, Health.CRITICAL)
            down = record.frame.tags[asset_id].operating_state in (
                OperatingState.STOPPED,
                OperatingState.MAINTENANCE,
            )
            if down:
                control = session.twin.controls[asset_id]
                assert control.stopped or control.manual_stop, "stopped for no reason"


def stormy(config: FactoryConfig) -> FactoryConfig:
    return changed(
        config,
        scenarios__nominal_baseline__autonomous_failures=True,
        failures__autonomous__mean_interval_s=250.0,
        failures__autonomous__minimum_gap_s=30.0,
    )


@pytest.mark.parametrize("seed", range(6))
def test_the_factory_heals_itself_through_many_random_faults(
    config: FactoryConfig, seed: int
) -> None:
    check = Invariants()
    story = Story(stormy(config), "nominal_baseline", seed, check)
    for _ in range(10):
        story.run(story.session.simulated_time + 800)
        now = story.session.simulated_time
        stuck = {e: now - t for e, t in check.opened.items() if now - t > 2500}
        assert not stuck
    assert check.completed >= 10
    assert story.records[-1].frame.production.parts_finished > 300


def add_random_fault(session: SimulationSession, rng: random.Random) -> None:
    """Unlike the autonomous schedule, this may hit an asset that already has a fault."""
    plant = session.plant
    mode = rng.choice(list(plant.config.failures.modes))
    types = plant.config.failures.modes[mode].asset_types
    asset_id = rng.choice([a.id for a in plant.config.layout.assets if a.type in types])
    sensor_id = None
    if mode is FailureMode.SENSOR_DROPOUT:
        sensor_id = rng.choice([s.id for s in plant.config.sensors() if s.asset_id == asset_id])
    fault = FaultInjection(at_s=0, failure_mode=mode, asset_id=asset_id, sensor_id=sensor_id)
    plant.inject_fault(fault)


@pytest.mark.parametrize("seed", range(6))
def test_overlapping_faults_are_all_repaired(config: FactoryConfig, seed: int) -> None:
    rng = random.Random(seed)
    check = Invariants()

    def sabotage(session: SimulationSession, record: StepRecord) -> None:
        check(session, record)
        if session.simulated_time < 4000 and rng.random() < 0.01:
            add_random_fault(session, rng)

    story = Story(config, "nominal_baseline", seed, sabotage).run(10000)
    assert not check.opened
    assert not story.session.plant.faults.active
    assert check.completed >= 10


@pytest.mark.parametrize("seed", range(6))
def test_random_operator_commands_never_wedge_the_twin(config: FactoryConfig, seed: int) -> None:
    rng = random.Random(seed)
    check = Invariants()
    quiet_from = 5000.0

    def meddle(session: SimulationSession, record: StepRecord) -> None:
        check(session, record)
        now = session.simulated_time
        if now < quiet_from and rng.random() < 0.004:
            add_random_fault(session, rng)
        if now < quiet_from and rng.random() < 0.05:
            asset_id = rng.choice(list(record.frame.tags))
            command_id = f"op-{now}"
            session.submit(
                rng.choice(
                    [
                        StopAsset(command_id, asset_id),
                        StartAsset(command_id, asset_id),
                        StartAsset(command_id, asset_id),
                        SetSpeed(command_id, asset_id, rng.choice([0.5, 0.8, 1.0, 1.1])),
                    ]
                )
            )
        elif now >= quiet_from and now % 50 == 0:
            for asset_id in record.frame.tags:  # a patient operator, who starts everything
                session.submit(StartAsset(f"op-{now}-{asset_id}", asset_id))

    story = Story(config, "nominal_baseline", seed, meddle).run(quiet_from)
    finished = story.records[-1].frame.production.parts_finished
    story.run(quiet_from + 3000)
    now = story.session.simulated_time
    assert not {e: now - t for e, t in check.opened.items() if now - t > 2500}
    assert story.records[-1].frame.production.parts_finished > finished + 100
