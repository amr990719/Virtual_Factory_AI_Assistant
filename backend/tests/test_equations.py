import pytest

from factory.domain import equations as eq
from factory.domain.commands import StopAsset
from factory.domain.config import FactoryConfig
from factory.domain.enums import OperatingState, SensorKind
from factory.plant.plant import Plant
from support.helpers import changed


def equilibrium(config: FactoryConfig, efficiency: float, speed: float, boost: float) -> float:
    p = config.physics.cnc
    heat = eq.cnc_heat(p, eq.cnc_power(p, 1.0, speed), 0.0)
    return eq.thermal_equilibrium(
        heat, eq.cnc_cooling(p, efficiency, boost), config.physics.ambient_c
    )


@pytest.mark.parametrize(
    ("efficiency", "speed", "expected"), [(1.0, 1.0, 65.0), (0.1, 1.0, 130.0), (0.1, 0.7, 105.0)]
)
def test_reference_equilibria(
    config: FactoryConfig, efficiency: float, speed: float, expected: float
) -> None:
    assert equilibrium(config, efficiency, speed, 1.0) == pytest.approx(expected, abs=0.6)


def test_coolant_boost_only_helps_a_working_pump(config: FactoryConfig) -> None:
    healthy = equilibrium(config, 1.0, 1.0, 1.0) - equilibrium(config, 1.0, 1.0, 1.2)
    dead = equilibrium(config, 0.0, 1.0, 1.0) - equilibrium(config, 0.0, 1.0, 1.2)
    assert healthy > 4
    assert dead == 0


def test_euler_step_converges_to_the_equilibrium() -> None:
    temp = 25.0
    for _ in range(2000):
        temp = eq.thermal_step(temp, 2562, 64, 25, 5000, 1.0)
    assert temp == pytest.approx(eq.thermal_equilibrium(2562, 64, 25), abs=1e-6)


def test_vibration_formula(config: FactoryConfig) -> None:
    p = config.physics.cnc
    assert eq.vibration(p, 0.0, 1.0) == pytest.approx(2.0)
    assert eq.vibration(p, 0.5, 0.7) == pytest.approx(0.8 + 1.2 * 0.49 + 6 * 0.5 * 0.7)


def test_bearing_wear_doubles_every_ten_degrees_above_seventy(config: FactoryConfig) -> None:
    p = config.physics.cnc
    base = eq.bearing_wear_rate(p, 1e-4, 1.0, 1.0, 70.0)
    assert eq.bearing_wear_rate(p, 1e-4, 1.0, 1.0, 40.0) == base
    assert eq.bearing_wear_rate(p, 1e-4, 1.0, 1.0, 80.0) == pytest.approx(2 * base)
    assert eq.bearing_wear_rate(p, 1e-4, 1.0, 1.0, 90.0) == pytest.approx(4 * base)
    assert eq.bearing_wear_rate(p, 1e-4, 0.5, 1.0, 70.0) == pytest.approx(base / 2)


def test_energy_units() -> None:
    assert eq.energy_kwh(1000.0, 3600.0) == pytest.approx(1.0)


def test_energy_is_the_integral_of_power(config: FactoryConfig) -> None:
    plant = Plant(config, config.scenarios["nominal_baseline"])
    power_sum = 0.0
    for _ in range(300):
        frame = plant.step()
        power_sum += sum(t.power_w for t in frame.tags.values())
    assert frame.production.energy_kwh == pytest.approx(power_sum * config.physics.dt_s / 3.6e6)


def test_nominal_cncs_settle_near_65_degrees(config: FactoryConfig) -> None:
    plant = Plant(config, config.scenarios["nominal_baseline"])
    temps = []
    for _ in range(900):
        frame = plant.step()
        temps.append(frame.readings["CNC-04-TEMP"].value)
    assert sum(temps[-300:]) / 300 == pytest.approx(65.0, abs=1.5)


def _temperature_after(config: FactoryConfig, scenario: str, seconds: int) -> float:
    plant = Plant(config, config.scenarios[scenario], seed=5)
    for _ in range(seconds):
        frame = plant.step()
    value = frame.readings["CNC-01-TEMP"].value
    assert value is not None
    return value


def test_cooling_and_load_change_the_temperature_from_the_same_start(
    config: FactoryConfig,
) -> None:
    """Same seed, so the noise and bias are identical: only the physics differs."""
    nominal = _temperature_after(config, "nominal_baseline", 200)
    weaker = changed(config, physics__cnc__k_forced_w_per_k=30)
    phases = config.model_dump(mode="json")["layout"]["process"]["cnc"]["phases"]
    lighter = changed(
        config, layout__process__cnc__phases=[{**p, "load": p["load"] * 0.5} for p in phases]
    )
    # A warm start assumes nominal cooling and load, so start both variants cold instead.
    cold = {"scenarios__nominal_baseline__initial_condition": "cold"}
    base_cold = _temperature_after(changed(config, **cold), "nominal_baseline", 200)
    assert _temperature_after(changed(weaker, **cold), "nominal_baseline", 200) > base_cold + 5
    assert _temperature_after(changed(lighter, **cold), "nominal_baseline", 200) < base_cold - 5
    # The same warm start with a cooling fault at t = 60 s instead of none:
    assert _temperature_after(config, "cooling_failure", 200) > nominal + 20


def test_robot_current_follows_load_and_temperature_follows_duty(config: FactoryConfig) -> None:
    p = config.physics.robot
    plant = Plant(config, config.scenarios["nominal_baseline"])
    for _ in range(1200):
        tags = plant.step().tags["ROBOT-01"]
        assert tags.speed_actual_ratio is not None
        expected = p.i_idle_a + p.i_load_a * tags.load * tags.speed_actual_ratio
        assert plant.assets["ROBOT-01"].true_value(SensorKind.MOTOR_CURRENT) == pytest.approx(
            expected, rel=1e-3
        )
    busy = plant.assets["ROBOT-01"].true_value(SensorKind.TEMPERATURE)
    assert 45 < busy < 55
    for _ in range(1200):
        frame = plant.step([StopAsset("s", "CONV-01")])  # no more parts: idle current only
    idle_c = 25 + p.k_q * p.effective_voltage_v * p.i_idle_a / p.k_w_per_k
    assert frame.tags["ROBOT-01"].operating_state is OperatingState.STARVED
    assert plant.assets["ROBOT-01"].true_value(SensorKind.TEMPERATURE) == pytest.approx(
        idle_c, abs=1
    )
