"""§5 calibration targets for `cooling_failure`, in closed loop with the scripted test policy.

Milestone 2 repeats these targets with the real twin in place of `ScriptedCoolingPolicy`.
"""

import pytest

from factory.domain.config import FactoryConfig
from factory.domain.enums import OperatingState
from factory.runtime.session import SimulationSession
from support.policy import ScriptedCoolingPolicy

FAULT_AT = 60.0
# The scenario's own seed, plus others to show that the targets don't hang on one lucky seed.
SEEDS = [1001, 1, 2, 3, 4, 5]


def run(config: FactoryConfig, seed: int) -> tuple[dict[str, float], SimulationSession]:
    policy = ScriptedCoolingPolicy(config, "CNC-01", "ENG-AHMED")
    session = SimulationSession(config, "cooling_failure", seed=seed, controller=policy)
    while session.simulated_time < 600:
        session.step()
    return policy.times, session


@pytest.mark.parametrize("seed", SEEDS)
def test_cooling_failure_meets_the_calibration_targets(config: FactoryConfig, seed: int) -> None:
    times, session = run(config, seed)
    print(f"seed {seed}: {times}")
    assert 20 <= times["advisory"] - FAULT_AT <= 60
    assert 60 <= times["warning"] - FAULT_AT <= 120
    assert times["advisory"] < times["warning"]
    assert 120 <= times["trip"] - times["warning"] <= 240
    assert times["trip"] < times["below_75"] < times["repaired"]
    # That a restart waits for the repair is the scripted policy's doing. The interlock itself
    # belongs to the twin and is tested with it in Milestone 2.
    assert times["restart"] < 600
    assert session.plant.assets["CNC-01"].state is OperatingState.RUNNING
    assert session.plant.stations["CNC-01"].cooling_efficiency == 1.0  # type: ignore[attr-defined]


def test_degraded_cooling_recovers_with_derating_and_boost(config: FactoryConfig) -> None:
    """The plant side of `cooling_degraded`: a warning, then back below 80 °C without a trip."""
    policy = ScriptedCoolingPolicy(config, "CNC-01", "ENG-AHMED")
    session = SimulationSession(config, "cooling_degraded", controller=policy)
    temps = []
    while session.simulated_time < 1200:
        temps.append(session.step().frame.readings["CNC-01-TEMP"].value)
    assert "warning" in policy.times
    assert "trip" not in policy.times
    assert all(t is not None and t < 80 for t in temps[-200:])
