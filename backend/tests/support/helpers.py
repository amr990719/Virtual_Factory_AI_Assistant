"""Shared test helpers."""

from itertools import pairwise
from typing import Any

from factory.domain.config import FactoryConfig
from factory.plant.plant import Plant
from factory.runtime.session import Controller, OutcomeDigest, SimulationSession


def changed(config: FactoryConfig, **paths: Any) -> FactoryConfig:
    """A revalidated copy with some values replaced: `layout__process__cnc__output_capacity=1`."""
    data = config.model_dump(mode="json")
    for path, value in paths.items():
        *parents, leaf = path.split("__")
        node = data
        for key in parents:
            node = node[key]
        assert leaf in node, f"no such setting: {path}"
        node[leaf] = value
    return FactoryConfig.model_validate(data)


def run_digest(
    config: FactoryConfig,
    scenario: str,
    seconds: float,
    seed: int | None = None,
    controller: Controller | None = None,
) -> str:
    session = SimulationSession(config, scenario, seed=seed, controller=controller)
    digest = OutcomeDigest()
    while session.simulated_time < seconds:
        digest.add(session.step().frame)
    return digest.hexdigest()


def assert_parts_conserved(plant: Plant) -> None:
    """Every part is in exactly one physical place, and the ledger agrees on which."""
    floor = plant.floor().parts
    where = {p.part_id: (p.stage, p.owner_id) for p in floor}
    assert len(where) == len(floor), "a part is in two places"
    ledger = plant.ledger
    assert where == {p.part_id: (p.stage, p.owner_id) for p in ledger.active.values()}
    assert ledger.created == len(ledger.active) + ledger.finished + ledger.scrapped
    for buffer_id, store in plant._buffers().items():
        assert len(store.items) <= store.capacity, f"{buffer_id} overflowed"
    for conveyor in plant.conveyors.values():
        positions = [i.position_m for i in conveyor.belt]
        gap = conveyor.layout.part_spacing_m - 1e-6
        assert all(a - b >= gap for a, b in pairwise(positions))
        assert all(0 <= p <= conveyor.layout.length_m for p in positions)
