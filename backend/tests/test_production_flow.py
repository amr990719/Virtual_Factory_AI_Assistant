import random

import pytest

from factory.domain.commands import (
    AuthorizeRepair,
    Command,
    DispatchEngineer,
    SetSpeed,
    StartAsset,
    StopAsset,
)
from factory.domain.config import FactoryConfig, FaultInjection
from factory.domain.enums import FailureMode, MaintenanceEventType, OperatingState, PartStage
from factory.domain.observation import ObservationFrame
from factory.plant.plant import Plant
from support.helpers import assert_parts_conserved, changed

CNCS = [f"CNC-0{i}" for i in range(1, 6)]
ROBOTS = [f"ROBOT-0{i}" for i in range(1, 4)]


def advance(plant: Plant, seconds: int, *commands: Command) -> ObservationFrame:
    frame = plant.step(commands)
    for _ in range(seconds - 1):
        frame = plant.step()
    return frame


@pytest.mark.parametrize("scenario", ["nominal_baseline", "conveyor_jam", "cooling_failure"])
def test_parts_are_conserved_at_every_step(config: FactoryConfig, scenario: str) -> None:
    plant = Plant(config, config.scenarios[scenario])
    for _ in range(900):
        plant.step()
        assert_parts_conserved(plant)
    assert plant.ledger.finished > 0


@pytest.mark.parametrize("policy", ["resume", "scrap"])
@pytest.mark.parametrize("seed", range(4))
def test_parts_are_conserved_under_random_stops_and_starts(
    config: FactoryConfig, policy: str, seed: int
) -> None:
    varied = changed(config, layout__process__interrupted_part_policy=policy)
    plant = Plant(varied, varied.scenarios["nominal_baseline"], seed=seed)
    rng = random.Random(seed)
    for i in range(2500):
        commands: list[Command] = []
        if rng.random() < 0.15:
            asset_id = rng.choice(list(plant.assets))
            commands.append(
                rng.choice(
                    [
                        StopAsset(f"c{i}", asset_id),
                        StartAsset(f"c{i}", asset_id),
                        SetSpeed(f"c{i}", asset_id, rng.choice([0.3, 0.7, 1.0, 1.2])),
                    ]
                )
            )
        plant.step(commands)
        assert_parts_conserved(plant)
    assert plant.ledger.finished > 0
    assert (plant.ledger.scrapped > 0) == (policy == "scrap")


def test_finished_parts_follow_the_whole_route(config: FactoryConfig) -> None:
    plant = Plant(config, config.scenarios["nominal_baseline"])
    route: dict[str, list[PartStage]] = {}
    for _ in range(600):
        plant.step()
        for part in plant.floor().parts:
            stages = route.setdefault(part.part_id, [])
            if not stages or stages[-1] is not part.stage:
                stages.append(part.stage)
    finished = [stages for part_id, stages in route.items() if part_id not in plant.ledger.active]
    assert len(finished) == plant.ledger.finished > 20
    order = list(PartStage)
    for stages in finished:
        # Short stops in an output buffer can fall between two frames, but never out of order.
        assert [order.index(s) for s in stages] == sorted({order.index(s) for s in stages})
        assert {
            PartStage.MACHINING,
            PartStage.TRANSFER,
            PartStage.ASSEMBLY,
            PartStage.OUTBOUND,
        } <= (set(stages))


def test_stop_freezes_a_cycle_and_start_continues_it(config: FactoryConfig) -> None:
    plant = Plant(config, config.scenarios["nominal_baseline"])
    advance(plant, 15)
    stopped = plant.step([StopAsset("stop", "CNC-01")]).tags["CNC-01"]
    part = plant.stations["CNC-01"].part
    later = advance(plant, 100).tags["CNC-01"]
    assert later.operating_state is OperatingState.STOPPED
    assert (later.phase, later.phase_progress) == (stopped.phase, stopped.phase_progress)
    assert later.power_w == 0
    assert later.downtime_s == pytest.approx(101)
    running = plant.step([StartAsset("start", "CNC-01")]).tags["CNC-01"]
    assert running.operating_state is OperatingState.RUNNING
    assert plant.stations["CNC-01"].part is part
    assert advance(plant, 40).tags["CNC-01"].parts_completed == later.parts_completed + 1


def test_derating_stretches_the_cycle(config: FactoryConfig) -> None:
    def completed(speed: float) -> int:
        plant = Plant(config, config.scenarios["nominal_baseline"])
        frame = advance(plant, 1200, SetSpeed("s", "CNC-01", speed))
        return frame.tags["CNC-01"].parts_completed

    # 34 s of the 40 s cycle scale with speed: 34 / 0.7 + 6 = 54.6 s.
    assert completed(0.7) / completed(1.0) == pytest.approx(40 / 54.6, abs=0.06)


def test_starved_and_blocked_states(config: FactoryConfig) -> None:
    scarce = changed(
        config,
        layout__process__raw__arrival_interval_s=60.0,
        layout__process__raw__initial_stock=2,
    )
    frame = advance(Plant(scarce, scarce.scenarios["nominal_baseline"]), 300)
    assert sum(frame.tags[c].operating_state is OperatingState.STARVED for c in CNCS) >= 3

    plant = Plant(config, config.scenarios["nominal_baseline"])
    frame = advance(plant, 400, StopAsset("s", "CONV-01"))
    assert all(frame.tags[c].operating_state is OperatingState.BLOCKED for c in CNCS)
    assert all(frame.tags[r].operating_state is OperatingState.STARVED for r in ROBOTS)


class TestConveyorJam:
    """CONV-01 jams at t = 120 s."""

    def test_backpressure_starvation_and_symptoms(self, config: FactoryConfig) -> None:
        plant = Plant(config, config.scenarios["conveyor_jam"])
        before = advance(plant, 115)
        jammed = advance(plant, 400)

        for cnc in CNCS:
            assert jammed.tags[cnc].operating_state is OperatingState.BLOCKED
            out = jammed.buffers[f"{cnc}-OUT"]
            assert out.count == out.capacity
        assert jammed.buffers["RAW-BUFFER"].count == jammed.buffers["RAW-BUFFER"].capacity
        assert jammed.buffers["ASSEMBLY-BUFFER"].count == 0
        assert all(jammed.tags[r].operating_state is OperatingState.STARVED for r in ROBOTS)

        # High current and low measured speed, although the speed command is unchanged.
        assert jammed.tags["CONV-01"].speed_setpoint_ratio == 1.0
        speed = jammed.readings["CONV-01-SPEED"].value
        current = jammed.readings["CONV-01-CURRENT"].value
        nominal_current = before.readings["CONV-01-CURRENT"].value
        assert speed is not None and current is not None and nominal_current is not None
        assert speed < 0.1
        assert current > 2 * nominal_current

    def test_throughput_falls_then_recovers_after_the_repair(self, config: FactoryConfig) -> None:
        plant = Plant(config, config.scenarios["conveyor_jam"])
        frame = advance(plant, 500)
        stalled_at = frame.production.parts_finished
        assert advance(plant, 100).production.parts_finished == stalled_at

        commands: list[Command] = [
            StopAsset("stop", "CONV-01"),
            DispatchEngineer("go", "WO-1", "ENG-OMAR", "CONV-01"),
        ]
        restarted = False
        for _ in range(600):
            frame = plant.step(commands)
            assert_parts_conserved(plant)
            assert all(a.reason is None for a in frame.acks)
            commands = []
            for event in frame.maintenance_events:
                if event.event_type is MaintenanceEventType.INSPECTION_FINDING:
                    assert event.failure_modes == (FailureMode.CONVEYOR_JAM,)
                    commands = [AuthorizeRepair("fix", "WO-1", FailureMode.CONVEYOR_JAM)]
                elif event.event_type is MaintenanceEventType.REPAIR_COMPLETED:
                    commands = [StartAsset("start", "CONV-01")]
                    restarted = True
        assert restarted
        assert frame.production.parts_finished > stalled_at + 20
        assert all(frame.tags[c].operating_state is OperatingState.RUNNING for c in CNCS)
        assert frame.readings["CONV-01-SPEED"].value == pytest.approx(0.6, abs=0.05)
        current = frame.readings["CONV-01-CURRENT"].value
        assert current is not None and current < 3.0  # friction is back to normal too

    def test_an_empty_jammed_belt_is_not_reported_as_starved(self, config: FactoryConfig) -> None:
        plant = Plant(config, config.scenarios["nominal_baseline"])
        advance(plant, 5)
        plant.inject_fault(
            FaultInjection(at_s=0, failure_mode=FailureMode.CONVEYOR_JAM, asset_id="CONV-01")
        )
        frame = advance(plant, 400)
        assert not plant.conveyors["CONV-01"].belt
        assert frame.buffers["CNC-01-OUT"].count > 0
        assert frame.tags["CONV-01"].operating_state is OperatingState.RUNNING


@pytest.mark.parametrize("seed", range(5))
def test_nothing_enters_or_leaves_a_stopped_station(config: FactoryConfig, seed: int) -> None:
    """Stops land on every activity: processing, starved and blocked. Some restart at once."""
    plant = Plant(config, config.scenarios["nominal_baseline"], seed=seed)
    rng = random.Random(seed)
    stopped_while = set()
    for i in range(400):
        station = plant.stations[rng.choice(CNCS + ROBOTS)]
        # Alternately hold back and release the belts, to create blocked and starved stations.
        belt = StopAsset if (i // 12) % 2 else StartAsset
        belts = [belt(f"b{i}", "CONV-01"), belt(f"o{i}", "CONV-02")]
        stopped_while.add(station.state)
        before = (station.part, station.parts_completed)
        for command in ([*belts, StopAsset(f"s{i}", station.id)], [], [], []):
            plant.step(command)
            assert (station.part, station.parts_completed) == before
            assert_parts_conserved(plant)
        plant.step([StartAsset(f"r{i}", station.id)])
        plant.step([StopAsset(f"q{i}", station.id), StartAsset(f"p{i}", station.id)])
        advance(plant, 10)
    assert {OperatingState.RUNNING, OperatingState.STARVED, OperatingState.BLOCKED} <= stopped_while
    frame = advance(plant, 600, StartAsset("x", "CONV-01"), StartAsset("y", "CONV-02"))
    assert all(frame.tags[c].operating_state is OperatingState.RUNNING for c in CNCS)  # no deadlock
