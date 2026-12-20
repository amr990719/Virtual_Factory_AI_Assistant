from collections import Counter

import pytest
from pydantic import ValidationError

from factory.domain.config import FactoryConfig, load_config
from factory.domain.enums import AssetType, FailureMode, SensorKind
from support.helpers import changed

REQUIRED_SCENARIOS = {
    "cooling_failure",
    "cooling_degraded",
    "cooling_failure_predictive",
    "bearing_wear",
    "conveyor_jam",
    "sensor_dropout",
    "nominal_baseline",
}


def test_factory_has_the_specified_assets_and_exactly_20_sensors(config: FactoryConfig) -> None:
    assert [a.id for a in config.layout.assets if a.type is AssetType.CNC] == [
        f"CNC-0{i}" for i in range(1, 6)
    ]
    assert sum(a.type is AssetType.ROBOT for a in config.layout.assets) == 3
    assert sum(a.type is AssetType.CONVEYOR for a in config.layout.assets) == 2

    by_type = Counter((config.asset(s.asset_id).type, s.spec.kind) for s in config.sensors())
    assert by_type == {
        (AssetType.CNC, SensorKind.TEMPERATURE): 5,
        (AssetType.CNC, SensorKind.VIBRATION): 5,
        (AssetType.ROBOT, SensorKind.TEMPERATURE): 3,
        (AssetType.ROBOT, SensorKind.MOTOR_CURRENT): 3,
        (AssetType.CONVEYOR, SensorKind.BELT_SPEED): 2,
        (AssetType.CONVEYOR, SensorKind.MOTOR_CURRENT): 2,
    }


def test_scenarios_and_engineers_match_the_spec(config: FactoryConfig) -> None:
    assert set(config.scenarios) == REQUIRED_SCENARIOS
    reactive = config.scenarios["cooling_failure"]
    predictive = config.scenarios["cooling_failure_predictive"]
    assert (reactive.seed, reactive.faults) == (predictive.seed, predictive.faults)
    assert predictive.early_inspection and not reactive.early_inspection
    owners = {e.name: e.responsible_for for e in config.layout.engineers}
    assert owners == {
        "Ahmed": ("CNC-01", "CNC-02", "CNC-03"),
        "Omar": ("CNC-04", "CNC-05", "CONV-01", "CONV-02"),
        "Sara": ("ROBOT-01", "ROBOT-02", "ROBOT-03"),
    }


def test_version_identifies_content(config: FactoryConfig) -> None:
    assert load_config().version == config.version
    assert changed(config, physics__cnc__k_forced_w_per_k=45).version != config.version


@pytest.mark.parametrize(
    "change",
    [
        {"physics__cnc__c_thermal_j_per_k": -1},
        {"physics__cnc__c_thermal_j_per_k": 50},  # explicit Euler would be unstable at dt = 1 s
        {"physics__dt_s": 0},
        {"layout__process__raw__initial_stock": 99},
        {"layout__process__cnc__output_capacity": 0},
        {"layout__process__interrupted_part_policy": "forget"},
        {"layout__assets": []},
    ],
)
def test_invalid_values_are_rejected(config: FactoryConfig, change: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        changed(config, **change)


def test_unknown_keys_are_rejected(config: FactoryConfig) -> None:
    data = config.model_dump(mode="json")
    data["physics"]["cnc"]["forced_temperature"] = 90
    with pytest.raises(ValidationError, match="forced_temperature"):
        FactoryConfig.model_validate(data)


def test_faults_must_fit_their_asset(config: FactoryConfig) -> None:
    data = config.model_dump(mode="json")
    data["scenarios"]["cooling_failure"]["faults"][0]["asset_id"] = "CONV-01"
    with pytest.raises(ValidationError, match="does not apply"):
        FactoryConfig.model_validate(data)


def test_fault_effects_are_parameters_never_readings_or_states(config: FactoryConfig) -> None:
    for mode in FailureMode:
        effects = config.failures.modes[mode].effects.model_dump(exclude_none=True)
        assert effects, mode
        assert not any("temperature" in name or "state" in name for name in effects)


@pytest.mark.parametrize(
    "change",
    [
        {"layout__conveyors__CONV-01__discharge_to": "ASSEMBLY_BUFFER"},
        {"layout__conveyors__CONV-01__discharge_to": "FINISHED-GOODS"},
        {"failures__modes__COOLING_FAILURE__effects": {"belt_speed_factor": 0.5}},
        {"failures__modes__SENSOR_DROPOUT__effects": {"cooling_efficiency": 0.5}},
        {"failures__modes__COOLING_FAILURE__effects": {}},
    ],
)
def test_settings_without_effect_are_rejected(
    config: FactoryConfig, change: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        changed(config, **change)
