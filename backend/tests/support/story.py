"""Runs a closed-loop scenario and offers convenient access to what happened."""

from collections.abc import Callable

from factory.domain.config import FactoryConfig
from factory.domain.events import AlertRaised, FactoryEvent, Payload, WorkOrderChanged
from factory.domain.observation import MaintenanceEvent
from factory.plant.truth import MemoryTruthLog
from factory.runtime.session import SimulationSession, StepRecord


class Story:
    def __init__(
        self,
        config: FactoryConfig,
        scenario: str,
        seed: int | None = None,
        each_step: Callable[[SimulationSession, StepRecord], None] | None = None,
    ) -> None:
        self.truth = MemoryTruthLog()
        self.session = SimulationSession(config, scenario, seed=seed, truth=self.truth)
        self.each_step = each_step
        self.records: list[StepRecord] = []
        self.events: list[FactoryEvent] = []
        self.maintenance: list[MaintenanceEvent] = []

    def run(self, until_s: float) -> "Story":
        while self.session.simulated_time < until_s:
            record = self.session.step()
            self.records.append(record)
            self.events += record.events
            self.maintenance += record.frame.maintenance_events
            if self.each_step is not None:
                self.each_step(self.session, record)
        return self

    def of[P: Payload](self, kind: type[P]) -> list[tuple[float, str, P]]:
        return [
            (e.simulated_time, e.asset_id, e.payload)
            for e in self.events
            if isinstance(e.payload, kind)
        ]

    def alert_times(self, asset_id: str) -> dict[str, float]:
        """First time of each rule, by the rule's name without the asset."""
        times: dict[str, float] = {}
        for time, owner, payload in self.of(AlertRaised):
            if owner == asset_id:
                times.setdefault(payload.alert.rule_id.split(":", 1)[1], time)
        return times

    def work_order_ids(self) -> set[str]:
        return {p.work_order.work_order_id for _, _, p in self.of(WorkOrderChanged)}

    def reading(self, time: float, sensor_id: str) -> float:
        value = self.records[round(time) - 1].frame.readings[sensor_id].value
        assert value is not None
        return value
