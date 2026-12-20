"""The published contract matches the code, and the examples match the contract."""

import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from pydantic import TypeAdapter

from factory.contract import models as m
from factory.contract.build import SnapshotBuilder, build_events, build_layout
from factory.contract.publish import REQUESTS, RESPONSES, as_text, schemas
from factory.domain.config import FactoryConfig
from factory.runtime.session import SimulationSession

CONTRACT = Path(__file__).resolve().parents[2] / "docs" / "contract"
EXAMPLES = sorted((CONTRACT / "examples").glob("*.json"))


def test_the_published_schemas_are_up_to_date() -> None:
    """If this fails, run `uv run factory-contract`, and think about SCHEMA_VERSION."""
    published = {p.name: p.read_text("utf-8") for p in (CONTRACT / "schemas").glob("*.json")}
    assert published == {f"{n}.schema.json": as_text(s) for n, s in schemas().items()}


def test_every_schema_has_an_example() -> None:
    assert {p.name.split(".")[0] for p in EXAMPLES} == set(schemas())


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_the_examples_are_valid(path: Path) -> None:
    name = path.name.split(".")[0]
    example = json.loads(path.read_text("utf-8"))
    schema = schemas()[name]
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(example)
    TypeAdapter((RESPONSES | REQUESTS)[name]).validate_python(example, strict=False)


def test_clients_may_meet_new_fields_but_never_miss_one() -> None:
    example = json.loads((CONTRACT / "examples/state-message.snapshot.json").read_text("utf-8"))
    validator = Draft202012Validator(schemas()["state-message"])
    extended = copy.deepcopy(example)
    extended["snapshot"]["machines"][0]["added_later"] = 1
    assert validator.is_valid(extended)
    for field in ("schema_version", "type", "status", "snapshot", "events"):
        assert not validator.is_valid({k: v for k, v in example.items() if k != field})
    assert not validator.is_valid(example | {"type": "something"})


def test_the_headline_example_shows_the_loop() -> None:
    example = json.loads((CONTRACT / "examples/state-message.snapshot.json").read_text("utf-8"))
    snapshot = m.StateMessage.model_validate(example).snapshot
    machine = next(x for x in snapshot.machines if x.asset_id == "CNC-01")
    assert machine.stopped_by_twin and machine.alert_ids and machine.failed_restart_checks
    (order,) = snapshot.work_orders
    assert order.confirmed_causes == ["COOLING_FAILURE"]
    assert any(e.phase == "REPAIRING" for e in snapshot.engineers)


def numbers(value: Any) -> list[float]:
    if isinstance(value, dict):
        return [n for v in value.values() for n in numbers(v)]
    if isinstance(value, list):
        return [n for v in value for n in numbers(v)]
    return [value] if isinstance(value, float) else []


@pytest.mark.parametrize("scenario", ["cooling_failure", "conveyor_jam", "sensor_dropout"])
def test_snapshots_agree_with_the_layout_at_every_step(
    config: FactoryConfig, scenario: str
) -> None:
    """Every ID resolves, every part is in one place, and progress stays within 0 and 1."""
    layout = build_layout(config)
    machines = {x.asset_id: x for x in layout.machines}
    conveyors = {x.asset_id: x for x in layout.conveyors}
    buffers = {x.buffer_id: x for x in layout.buffers}
    phases = {i: [p.name for p in x.cycle] for i, x in machines.items()}
    session = SimulationSession(config, scenario)
    builder = SnapshotBuilder(config)
    with_phase = 0
    for _ in range(400):
        record = session.step()
        snapshot = builder.snapshot(session.run, record, session.floor())
        assert [x.asset_id for x in snapshot.machines] == list(machines)
        assert [x.sensor_id for x in snapshot.sensors] == [x.sensor_id for x in layout.sensors]
        assert {x.buffer_id: x.capacity for x in snapshot.buffers} == {
            i: b.capacity for i, b in buffers.items()
        }
        assert record.twin is not None
        for x in snapshot.machines:
            checks = record.twin.assets[x.asset_id].restart_checks
            blocked = None if checks is None else [c for c, passed in checks.items() if not passed]
            assert x.failed_restart_checks == blocked
            if x.phase is not None:
                with_phase += 1
                assert x.phase in phases[x.asset_id]
                assert x.phase_progress is not None and 0 <= x.phase_progress <= 1
        ids = [p.part_id for p in snapshot.workpieces]
        assert len(set(ids)) == len(ids) == snapshot.production.work_in_progress
        held = {i: 0 for i in buffers}
        for part in snapshot.workpieces:
            if part.owner_id in conveyors:
                assert part.progress is not None and 0 <= part.progress <= 1
            elif part.owner_id in buffers:
                assert part.slot is not None and 0 <= part.slot < buffers[part.owner_id].capacity
                held[part.owner_id] += 1
            else:
                machine = next(x for x in snapshot.machines if x.asset_id == part.owner_id)
                assert machine.part_id == part.part_id
        assert held == {x.buffer_id: x.count for x in snapshot.buffers}
        alerts = {a.alert_id for a in snapshot.alerts}
        assert {i for x in snapshot.machines for i in x.alert_ids} == alerts
        data = snapshot.model_dump(mode="json")
        assert all(math.isfinite(n) for n in numbers(data))
        assert m.Snapshot.model_validate_json(snapshot.model_dump_json()) == snapshot
        for event in build_events(record):
            assert event.summary and event.run_id == session.run.run_id
    assert with_phase > 1000


def test_event_ids_are_unique_and_repeatable(config: FactoryConfig) -> None:
    session = SimulationSession(config, "cooling_failure")
    records = [session.step() for _ in range(330)]
    events = [e for r in records for e in build_events(r)]
    again = [e for r in records for e in build_events(r)]
    assert events == again
    assert len({e.event_id for e in events}) == len(events) >= 15
