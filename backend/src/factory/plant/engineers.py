"""Maintenance engineers: finite SimPy resources that walk, inspect, wait and repair."""

from collections.abc import Callable, Generator
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

import numpy as np
import simpy

from factory.domain.config import Engineer, FactoryConfig, Point
from factory.domain.enums import EngineerPhase, FailureMode, MaintenanceEventType
from factory.domain.observation import EngineerStatus, MaintenanceEvent

from .assets import PlantAsset
from .clock import PlantClock
from .faults import FaultManager
from .rng import Stream, generator, triangular


@dataclass(slots=True)
class Job:
    work_order_id: str
    engineer_id: str
    asset_id: str
    decision: simpy.Event  # succeeds with a FailureMode to repair, or None to go home
    awaiting_decision: bool = False


@dataclass(slots=True)
class EngineerBody:
    """One person. `resource` has capacity 1: one job at a time."""

    spec: Engineer
    resource: simpy.Resource
    rng: np.random.Generator
    phase: EngineerPhase = EngineerPhase.HOME
    route: tuple[Point, ...] = ()
    phase_started_at: float = 0.0
    phase_ends_at: float | None = None
    job: Job | None = None


def walking_route(config: FactoryConfig, home: Point, asset_id: str) -> tuple[Point, ...]:
    """Home → aisle → along the aisle → (waypoints) → the asset's service point."""
    asset = config.asset(asset_id)
    aisle = config.layout.aisle_y
    first = asset.service_route[0] if asset.service_route else asset.service_point
    return (
        home,
        Point(x=home.x, y=aisle),
        Point(x=first.x, y=aisle),
        *asset.service_route,
        asset.service_point,
    )


def route_length(route: tuple[Point, ...]) -> float:
    return sum(a.distance_to(b) for a, b in pairwise(route))


def point_along(route: tuple[Point, ...], distance_m: float) -> Point:
    for a, b in pairwise(route):
        leg = a.distance_to(b)
        if leg > 0 and distance_m <= leg:
            f = max(0.0, distance_m / leg)
            return Point(x=a.x + f * (b.x - a.x), y=a.y + f * (b.y - a.y))
        distance_m -= leg
    return route[-1]


class MaintenanceCrew:
    def __init__(
        self,
        config: FactoryConfig,
        clock: PlantClock,
        assets: dict[str, PlantAsset],
        faults: FaultManager,
        emit: Callable[[MaintenanceEvent], None],
        seed: int,
    ) -> None:
        self.config = config
        self.clock = clock
        self.assets = assets
        self.faults = faults
        self.emit = emit
        self.people = {
            e.id: EngineerBody(
                e,
                simpy.Resource(clock.env, capacity=1),
                generator(seed, Stream.MAINTENANCE, e.id),
            )
            for e in config.layout.engineers
        }
        self.jobs: dict[str, Job] = {}

    # --- Commands. Each returns a rejection reason, or None when applied. ---

    def dispatch(self, work_order_id: str, engineer_id: str, asset_id: str) -> str | None:
        """A job for a busy engineer waits until they are home again."""
        if engineer_id not in self.people:
            return f"unknown engineer {engineer_id}"
        if work_order_id in self.jobs:
            return f"{work_order_id} already has an engineer"
        job = Job(work_order_id, engineer_id, asset_id, self.clock.env.event())
        self.jobs[work_order_id] = job
        self.clock.env.process(self._carry_out(job))
        return None

    def authorize_repair(self, work_order_id: str, failure_mode: FailureMode) -> str | None:
        job = self.jobs.get(work_order_id)
        if job is None or not job.awaiting_decision:
            return f"nobody is waiting for a decision on {work_order_id}"
        asset = self.assets[job.asset_id]
        if asset.locked_out:
            return f"{job.asset_id} is already being repaired"
        if asset.enabled:
            return f"{job.asset_id} must be stopped before a repair"
        mode = self.config.failures.modes[failure_mode]
        if asset.asset.type not in mode.asset_types:
            return f"{failure_mode} does not apply to {job.asset_id}"
        if mode.required_skill not in self.people[job.engineer_id].spec.skills:
            return f"{job.engineer_id} lacks the skill {mode.required_skill}"
        asset.locked_out = True  # from this moment, so nothing can start it in between
        self._decide(job, failure_mode)
        return None

    def release(self, work_order_id: str) -> str | None:
        job = self.jobs.get(work_order_id)
        if job is None or not job.awaiting_decision:
            return f"nobody is waiting for a decision on {work_order_id}"
        self._decide(job, None)
        return None

    def _decide(self, job: Job, failure_mode: FailureMode | None) -> None:
        job.awaiting_decision = False
        job.decision.succeed(failure_mode)

    # --- Physical work ---

    def _carry_out(self, job: Job) -> Generator[simpy.Event, Any, None]:
        body = self.people[job.engineer_id]
        with body.resource.request() as turn:
            yield turn
            body.job = job
            body.route = walking_route(self.config, body.spec.home, job.asset_id)
            travel_s = route_length(body.route) / self.config.layout.walking_speed_m_s

            self._emit(MaintenanceEventType.ENGINEER_DISPATCHED, job)
            yield self._begin(body, EngineerPhase.WALKING_TO_ASSET, travel_s)
            self._emit(MaintenanceEventType.ENGINEER_ARRIVED, job)

            yield self._begin(body, EngineerPhase.INSPECTING, self._inspection_time(job, body))
            findings = self.faults.findings(job.asset_id)
            self._emit(MaintenanceEventType.INSPECTION_FINDING, job, findings)

            self._enter(body, EngineerPhase.AWAITING_DECISION, None)
            job.awaiting_decision = True
            failure_mode: FailureMode | None = yield job.decision

            if failure_mode is not None:
                repair_time = self.config.failures.modes[failure_mode].repair_time_s
                self._emit(MaintenanceEventType.REPAIR_STARTED, job, (failure_mode,))
                yield self._begin(body, EngineerPhase.REPAIRING, triangular(body.rng, repair_time))
                self.faults.repair(job.asset_id, failure_mode)
                self.assets[job.asset_id].locked_out = False
                self._emit(MaintenanceEventType.REPAIR_COMPLETED, job, (failure_mode,))

            yield self._begin(body, EngineerPhase.RETURNING, travel_s)
            self._emit(MaintenanceEventType.ENGINEER_RETURNED, job)
            body.job = None
            self._enter(body, EngineerPhase.HOME, None)
            del self.jobs[job.work_order_id]

    def _inspection_time(self, job: Job, body: EngineerBody) -> float:
        catalogue = self.config.failures
        findings = self.faults.findings(job.asset_id)
        if findings:
            return triangular(body.rng, catalogue.modes[findings[0]].inspection_time_s)
        return triangular(body.rng, catalogue.inspection_without_fault_s)

    def _enter(self, body: EngineerBody, phase: EngineerPhase, duration_s: float | None) -> None:
        body.phase = phase
        body.phase_started_at = self.clock.now
        body.phase_ends_at = None if duration_s is None else self.clock.now + duration_s

    def _begin(self, body: EngineerBody, phase: EngineerPhase, duration_s: float) -> simpy.Event:
        self._enter(body, phase, duration_s)
        return self.clock.env.timeout(duration_s)

    def _emit(
        self, event_type: MaintenanceEventType, job: Job, modes: tuple[FailureMode, ...] = ()
    ) -> None:
        self.emit(
            MaintenanceEvent(
                event_type,
                self.clock.now,
                job.work_order_id,
                job.engineer_id,
                job.asset_id,
                modes,
            )
        )

    # --- Outputs ---

    def status(self, engineer_id: str) -> EngineerStatus:
        body = self.people[engineer_id]
        position = self._position(body)
        # The inspection time depends on the hidden fault, so its end must not be announced.
        inspecting = body.phase is EngineerPhase.INSPECTING
        return EngineerStatus(
            engineer_id=engineer_id,
            phase=body.phase,
            x=position.x,
            y=position.y,
            work_order_id=body.job.work_order_id if body.job else None,
            asset_id=body.job.asset_id if body.job else None,
            phase_started_at=body.phase_started_at,
            phase_ends_at=None if inspecting else body.phase_ends_at,
        )

    def _position(self, body: EngineerBody) -> Point:
        if body.phase is EngineerPhase.HOME:
            return body.spec.home
        walked = (self.clock.now - body.phase_started_at) * self.config.layout.walking_speed_m_s
        if body.phase is EngineerPhase.WALKING_TO_ASSET:
            return point_along(body.route, walked)
        if body.phase is EngineerPhase.RETURNING:
            return point_along(body.route[::-1], walked)
        return body.route[-1]
