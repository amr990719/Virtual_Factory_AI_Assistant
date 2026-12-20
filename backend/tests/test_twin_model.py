"""The expected-behaviour model follows a healthy machine through every change of its tags."""

from dataclasses import replace

import pytest

from factory.domain.commands import AssetCommand, SetCoolantBoost, SetSpeed, StartAsset, StopAsset
from factory.domain.config import FactoryConfig
from factory.domain.enums import FailureMode, MaintenanceEventType, OperatingState, SensorKind
from factory.domain.observation import MaintenanceEvent
from support.bench import TwinBench
from support.story import Story


@pytest.mark.parametrize(
    ("asset_id", "commands"),
    [
        ("CNC-01", [StopAsset("a", "CNC-01"), StartAsset("b", "CNC-01")]),
        ("CNC-01", [SetCoolantBoost("a", "CNC-01", 1.2), SetCoolantBoost("b", "CNC-01", 1.0)]),
        ("CNC-01", [SetSpeed("a", "CNC-01", 0.5), SetSpeed("b", "CNC-01", 1.2)]),
        ("ROBOT-01", [StopAsset("a", "ROBOT-01"), StartAsset("b", "ROBOT-01")]),
        ("ROBOT-01", [SetSpeed("a", "ROBOT-01", 0.5), SetSpeed("b", "ROBOT-01", 1.2)]),
        ("CONV-01", [StopAsset("a", "CONV-01"), StartAsset("b", "CONV-01")]),
    ],
    ids=["cnc-stop", "cnc-boost", "cnc-speed", "robot-stop", "robot-speed", "conveyor-stop"],
)
def test_a_healthy_machine_stays_close_to_the_model(
    config: FactoryConfig, asset_id: str, commands: list[AssetCommand]
) -> None:
    story = Story(config, "nominal_baseline").run(300)
    for command in commands:
        story.session.submit(command)
        story.run(story.session.simulated_time + 300)
    views = [r.twin.assets[asset_id] for r in story.records[200:] if r.twin]
    expected = [v.expected for v in views if v.expected is not None]
    largest = max(abs(v.residual) for v in views if v.residual is not None)
    if views[0].expected_kind is SensorKind.TEMPERATURE:
        assert max(expected) - min(expected) > 4  # the change was worth following
        assert largest < 2.5
    else:
        assert min(expected) == 0 < max(expected)
        assert largest < 0.4
    assert not story.events


def test_the_belt_model_follows_the_number_of_parts(config: FactoryConfig) -> None:
    """A full belt draws more current. That must not look like a fault, nor be ignored."""
    story = Story(config, "nominal_baseline").run(600)
    current = [r.twin.assets["CONV-01"] for r in story.records if r.twin]
    loads = [r.frame.tags["CONV-01"].load for r in story.records]
    empty = next(v.expected for v, load in zip(current, loads, strict=True) if load == 0)
    busiest = max(range(len(loads)), key=loads.__getitem__)
    assert empty is not None
    per_load = config.physics.conveyor.i_load_a
    assert current[busiest].expected == pytest.approx(empty + per_load * loads[busiest])
    assert loads[busiest] > 0.1


def test_a_blocked_machine_is_expected_to_cool(config: FactoryConfig) -> None:
    """Without a place for its parts a CNC idles: no load, less heat, and no fault."""
    story = Story(config, "nominal_baseline").run(300)
    story.session.submit(StopAsset("a", "CONV-01"))
    story.run(800)
    last = story.records[-1]
    assert last.twin is not None
    assert last.frame.tags["CNC-01"].operating_state is OperatingState.BLOCKED
    view = last.twin.assets["CNC-01"]
    assert view.expected is not None and view.residual is not None
    assert view.expected < 55
    assert abs(view.residual) < 2.5


def test_a_light_cut_is_expected_to_run_cooler(config: FactoryConfig) -> None:
    bench = TwinBench(config)
    bench.step(30)
    bench.tags = {**bench.tags, "CNC-01": replace(bench.tags["CNC-01"], load=0.5)}
    expected = bench.step(1000).assets["CNC-01"].expected
    # 0.61 · (800 W + 0.5 · 3400 W) / 64 W/K above 25 °C
    assert expected == pytest.approx(48.8, abs=0.1)


def test_restart_waits_for_the_vibration_to_stay_low_too(config: FactoryConfig) -> None:
    bench = TwinBench(config)
    bench.step(30)
    bench.readings["CNC-01-VIB"] = 8.0
    bench.step(10)
    for kind in (MaintenanceEventType.INSPECTION_FINDING, MaintenanceEventType.REPAIR_COMPLETED):
        wear = (FailureMode.BEARING_WEAR,)
        event = MaintenanceEvent(kind, bench.time, "WO-0001", "ENG-AHMED", "CNC-01", wear)
        bench.maintenance = [event]
        bench.step()
    bench.readings["CNC-01-VIB"] = 2.0
    low_since = bench.time + 1
    bench.step(30)
    assert bench.sent(StartAsset, "CNC-01") == [low_since + 15]
