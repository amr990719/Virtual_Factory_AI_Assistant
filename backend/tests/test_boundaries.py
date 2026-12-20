"""The plant/twin boundary (§2): import contracts, and no latent truth in an observation."""

import dataclasses
import subprocess
import sys
from pathlib import Path
from typing import Any

from factory.domain.commands import DispatchEngineer
from factory.domain.config import FactoryConfig
from factory.domain.enums import EngineerPhase, FailureMode, MaintenanceEventType
from factory.domain.knowledge import TwinKnowledge
from factory.domain.observation import AssetTags, EngineerStatus, ObservationFrame
from factory.plant.plant import Plant
from factory.plant.truth import MemoryTruthLog

BACKEND = Path(__file__).resolve().parents[1]
LINT = "from importlinter.cli import lint_imports_command; lint_imports_command()"


def lint_imports(cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", LINT, "--no-cache"], cwd=cwd, capture_output=True, text=True
    )


def test_import_contracts_hold() -> None:
    result = lint_imports(BACKEND)
    assert result.returncode == 0, result.stdout + result.stderr


def keys_and_strings(value: Any) -> set[str]:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        names = {f.name for f in dataclasses.fields(value)}
        return names.union(
            *(keys_and_strings(getattr(value, f.name)) for f in dataclasses.fields(value))
        )
    if isinstance(value, dict):
        return set(value).union(*(keys_and_strings(v) for v in value.values()))
    if isinstance(value, tuple | list):
        return set().union(*(keys_and_strings(v) for v in value))
    return {value} if isinstance(value, str) else set()


def test_observations_never_contain_latent_truth(config: FactoryConfig) -> None:
    """Faults are active, but nothing has been inspected, so no frame may mention them."""
    for scenario in ("cooling_failure", "bearing_wear", "conveyor_jam", "sensor_dropout"):
        truth = MemoryTruthLog()
        plant = Plant(config, config.scenarios[scenario], truth=truth)
        seen: set[str] = set()
        for _ in range(300):
            seen |= keys_and_strings(plant.step())
            seen |= keys_and_strings(plant.floor())
        latent = {
            name for sample in truth.samples for asset in sample.assets.values() for name in asset
        }
        assert truth.events and len(latent) >= 10
        assert not seen & latent
        assert not seen & set(FailureMode)
        assert not any("wear" in s or "health" in s or "fault" in s for s in seen)


def test_frame_fields_are_exactly_the_reviewed_ones() -> None:
    """A new field is a new way to leak. Check that it is observable before you add it here."""
    fields = {cls: {f.name for f in dataclasses.fields(cls)} for cls in (AssetTags, EngineerStatus)}
    assert fields[AssetTags] == {
        "asset_id",
        "operating_state",
        "speed_setpoint_ratio",
        "speed_actual_ratio",
        "load",
        "power_w",
        "coolant_boost",
        "parts_completed",
        "cycle_id",
        "phase",
        "phase_started_at",
        "phase_progress",
        "energy_kwh",
        "downtime_s",
    }
    assert fields[EngineerStatus] == {
        "engineer_id",
        "phase",
        "x",
        "y",
        "work_order_id",
        "asset_id",
        "phase_started_at",
        "phase_ends_at",
    }
    assert {f.name for f in dataclasses.fields(ObservationFrame)} == {
        "sequence",
        "simulated_time",
        "readings",
        "tags",
        "buffers",
        "engineers",
        "production",
        "acks",
        "maintenance_events",
    }


def test_only_measurements_reveal_a_cooling_fault_before_the_finding(config: FactoryConfig) -> None:
    """Two runs that differ only in a hidden fault must look the same apart from the readings."""
    healthy = Plant(config, config.scenarios["nominal_baseline"], seed=3)
    faulty = Plant(config, config.scenarios["cooling_failure"], seed=3)
    inspected = False
    for i in range(300):
        commands = [DispatchEngineer("d", "WO-1", "ENG-AHMED", "CNC-01")] if i == 100 else []
        a, b = healthy.step(commands), faulty.step(commands)
        events = a.maintenance_events + b.maintenance_events
        if any(e.event_type is MaintenanceEventType.INSPECTION_FINDING for e in events):
            break
        assert dataclasses.replace(a, readings={}) == dataclasses.replace(b, readings={})
        inspected |= b.engineers["ENG-AHMED"].phase is EngineerPhase.INSPECTING
    else:
        raise AssertionError("no inspection finding")
    assert inspected
    assert a.readings["CNC-01-TEMP"] != b.readings["CNC-01-TEMP"]


def test_the_twin_is_not_told_how_the_simulator_works(config: FactoryConfig) -> None:
    """Scenarios, fault effects, repair times, noise and the failure schedule stay out."""
    knowledge = TwinKnowledge.from_config(config)
    names = keys_and_strings(knowledge)
    for model in (knowledge.policy, knowledge.cnc, knowledge.robot, knowledge.conveyor):
        names |= set(type(model).model_fields)
    secret = {
        "scenarios",
        "faults",
        "effects",
        "repair_time_s",
        "noise_sd",
        "bias_sd",
        "autonomous",
    }
    assert not names & secret
    sources = [p.read_text(encoding="utf-8") for p in (BACKEND / "src/factory/twin").glob("*.py")]
    assert len(sources) >= 5
    assert not any("FactoryConfig" in text or "load_config" in text for text in sources)
