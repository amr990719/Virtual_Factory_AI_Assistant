"""The evaluation reads the truth log correctly. Its full report is in eval/reports/."""

from dataclasses import replace

from factory.domain.config import FactoryConfig
from factory.plant.truth import TruthEvent
from support.story import Story
from twin_evaluation import Alert, _explained, execute


def test_detection_times_match_the_run(config: FactoryConfig) -> None:
    run = execute(config, "cooling_failure", 1001, 600)
    story = Story(config, "cooling_failure").run(600)
    alerts = story.alert_times("CNC-01")
    (found,) = run.detections
    assert found.failure_mode == "COOLING_FAILURE"
    assert found.injected_at == 60
    assert found.first_alert_s == found.advisory_s == alerts["residual"] - 60
    assert found.warning_s == alerts["temperature:warning"] - 60
    assert found.critical_s == alerts["temperature:critical"] - 60
    assert found.confirmed_s and found.repaired_s and found.restarted_s
    assert found.critical_s < found.confirmed_s < found.repaired_s <= found.restarted_s
    assert run.tripped and not run.false_alarms
    assert run.downtime_s["CNC-01"] == story.records[-1].frame.tags["CNC-01"].downtime_s


def test_an_alert_without_a_fault_behind_it_is_a_false_alarm() -> None:
    fault = TruthEvent(60, "FAULT_INJECTED", "F1", "COOLING_FAILURE", "CNC-01", None, "scenario")
    alert = Alert(100, "CNC-01", "RESIDUAL", "ADVISORY", None)
    assert _explained(alert, [fault], {"F1": 300})
    assert _explained(alert, [fault], {})
    assert not _explained(replace(alert, time=50), [fault], {"F1": 300})
    assert not _explained(replace(alert, time=301), [fault], {"F1": 300})
    assert not _explained(replace(alert, asset_id="CNC-02"), [fault], {"F1": 300})


def test_a_false_alarm_is_counted(config: FactoryConfig) -> None:
    """A twin with a hair trigger must look bad, or the zero in the report means nothing."""
    data = config.model_dump(mode="json")
    data["twin"]["residuals"]["CNC"] |= {"threshold": 0.5, "clear": 0.1, "hold_s": 1}
    nervous = FactoryConfig.model_validate(data)
    assert execute(nervous, "nominal_baseline", 1, 300).false_alarms
    assert not execute(config, "nominal_baseline", 1, 300).false_alarms
