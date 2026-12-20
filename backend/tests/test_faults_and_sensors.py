import json
from itertools import pairwise
from pathlib import Path

import pytest

from factory.domain.config import FactoryConfig, FaultInjection
from factory.domain.enums import FailureMode, Quality
from factory.domain.observation import ObservationFrame
from factory.plant.plant import Plant
from factory.plant.truth import JsonlTruthLog, MemoryTruthLog
from support.helpers import changed


def run(plant: Plant, seconds: int) -> list[ObservationFrame]:
    return [plant.step() for _ in range(seconds)]


def mean_reading(frames: list[ObservationFrame], sensor_id: str) -> float:
    values = [f.readings[sensor_id].value for f in frames]
    good = [v for v in values if v is not None]
    return sum(good) / len(good)


def test_readings_are_truth_plus_fixed_bias_and_configured_noise(config: FactoryConfig) -> None:
    truth = MemoryTruthLog()
    plant = Plant(config, config.scenarios["nominal_baseline"], truth=truth)
    frames = run(plant, 2000)
    errors = []
    for frame, sample in zip(frames, truth.samples, strict=True):
        value = frame.readings["CNC-03-TEMP"].value
        assert value is not None
        errors.append(value - sample.assets["CNC-03"]["temperature_c"])
    mean = sum(errors) / len(errors)
    deviation = (sum((e - mean) ** 2 for e in errors) / len(errors)) ** 0.5
    assert mean == pytest.approx(plant.sensors["CNC-03-TEMP"].bias, abs=0.03)
    assert deviation == pytest.approx(0.3, rel=0.1)


def test_dropout_hides_the_reading_but_not_the_machine(config: FactoryConfig) -> None:
    frames = run(Plant(config, config.scenarios["sensor_dropout"]), 120)
    assert frames[50].readings["CNC-02-TEMP"].quality is Quality.GOOD
    lost = frames[-1].readings["CNC-02-TEMP"]
    assert (lost.value, lost.quality, lost.sampled_at) == (None, Quality.MISSING, None)
    assert frames[-1].readings["CNC-02-VIB"].quality is Quality.GOOD
    assert frames[-1].tags["CNC-02"].power_w > 0


def test_stale_mode_repeats_the_last_sample_with_its_old_timestamp(config: FactoryConfig) -> None:
    stale = changed(config, failures__modes__SENSOR_DROPOUT__effects__sensor_output="stale")
    frames = run(Plant(stale, stale.scenarios["sensor_dropout"]), 120)
    last_good = [f.readings["CNC-02-TEMP"] for f in frames if f.simulated_time < 60][-1]
    reading = frames[-1].readings["CNC-02-TEMP"]
    assert reading.quality is Quality.STALE
    assert (reading.value, reading.sampled_at) == (last_good.value, 59.0)


def test_bearing_wear_raises_vibration_gradually_without_a_jump(config: FactoryConfig) -> None:
    frames = run(Plant(config, config.scenarios["bearing_wear"]), 600)
    minutes = [mean_reading(frames[i : i + 60], "CNC-03-VIB") for i in range(60, 600, 60)]
    assert minutes == sorted(minutes)
    assert max(b - a for a, b in pairwise(minutes)) < 2.0
    assert minutes[0] < 4.5 < 7.1 < minutes[-1]


def test_manual_injection_is_visible_only_through_its_effects(config: FactoryConfig) -> None:
    truth = MemoryTruthLog()
    plant = Plant(config, config.scenarios["nominal_baseline"], truth=truth)
    run(plant, 10)
    fault = FaultInjection(at_s=0, failure_mode=FailureMode.COOLING_FAILURE, asset_id="CNC-05")
    plant.inject_fault(fault)
    frames = run(plant, 120)
    assert mean_reading(frames[-5:], "CNC-05-TEMP") > 85
    assert [(e.event_type, e.origin, e.asset_id) for e in truth.events] == [
        ("FAULT_INJECTED", "manual", "CNC-05")
    ]


def test_autonomous_failures_are_seeded_and_never_stack_on_one_asset(config: FactoryConfig) -> None:
    varied = changed(
        config,
        scenarios__nominal_baseline__autonomous_failures=True,
        failures__autonomous__mean_interval_s=400.0,
        failures__autonomous__minimum_gap_s=100.0,
    )

    def schedule(seed: int) -> list[tuple[float, str, str]]:
        truth = MemoryTruthLog()
        run(Plant(varied, varied.scenarios["nominal_baseline"], seed, truth), 4000)
        assert all(e.origin == "autonomous" for e in truth.events)
        return [(e.simulated_time, e.failure_mode, e.asset_id) for e in truth.events]

    first = schedule(1)
    assert len(first) >= 3
    assert first == schedule(1)
    assert first != schedule(2)
    assets = [asset_id for _, _, asset_id in first]
    assert len(assets) == len(set(assets))  # nothing is repaired in this open-loop run


def test_truth_log_file_records_latent_state_and_faults(
    config: FactoryConfig, tmp_path: Path
) -> None:
    log = JsonlTruthLog(tmp_path / "truth.jsonl")
    run(Plant(config, config.scenarios["cooling_failure"], truth=log), 70)
    log.close()
    records = [json.loads(line) for line in (tmp_path / "truth.jsonl").read_text().splitlines()]
    samples = [r for r in records if r["record"] == "sample"]
    events = [r for r in records if r["record"] == "event"]
    assert len(samples) == 70
    assert samples[0]["assets"]["CNC-01"]["cooling_efficiency"] == 1.0
    assert samples[-1]["assets"]["CNC-01"]["cooling_efficiency"] == 0.1
    assert [(e["simulated_time"], e["failure_mode"]) for e in events] == [(60.0, "COOLING_FAILURE")]
