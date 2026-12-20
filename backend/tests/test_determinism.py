import asyncio
from dataclasses import replace

import pytest

from factory.domain.commands import CommandOrigin, CommandRecord
from factory.domain.config import FactoryConfig
from factory.domain.enums import AckStatus
from factory.domain.observation import ObservationFrame
from factory.plant.plant import Plant
from factory.runtime.pacing import PacedRunner
from factory.runtime.session import OutcomeDigest, SimulationSession, StepRecord
from support.helpers import changed, run_digest


class FakeTime:
    """A wall clock that only moves when something sleeps (or is made to lag)."""

    def __init__(self) -> None:
        self.now = 0.0

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        await asyncio.sleep(0)


def paced_digest(config: FactoryConfig, pace: float | None, seconds: float) -> tuple[str, float]:
    session = SimulationSession(config, "cooling_failure")
    digest = OutcomeDigest()
    fake = FakeTime()

    async def on_step(record: StepRecord) -> None:
        digest.add(record)

    runner = PacedRunner(session, pace, on_step, fake.clock, fake.sleep)
    asyncio.run(runner.run(until_s=seconds))
    return digest.hexdigest(), fake.now


@pytest.mark.parametrize(
    "scenario", ["cooling_failure", "conveyor_jam", "bearing_wear", "sensor_dropout"]
)
def test_same_seed_gives_identical_outcomes(config: FactoryConfig, scenario: str) -> None:
    assert run_digest(config, scenario, 400) == run_digest(config, scenario, 400)


def test_the_digest_covers_everything_except_run_id_and_wall_clock(config: FactoryConfig) -> None:
    record = SimulationSession(config, "nominal_baseline").step()
    command = CommandRecord(
        "op-1", CommandOrigin.OPERATOR, "StopAsset", "CNC-01", {}, AckStatus.APPLIED, None
    )

    def digest(changed: StepRecord) -> str:
        outcome = OutcomeDigest()
        outcome.add(changed)
        return outcome.hexdigest()

    same = replace(record, run_id="other", recorded_at_utc="other")
    assert digest(same) == digest(record)
    for other in (
        replace(record, frame=replace(record.frame, readings={})),
        replace(record, twin=None),
        replace(record, commands=(command,)),
    ):
        assert digest(other) != digest(record)


def test_different_seeds_differ(config: FactoryConfig) -> None:
    assert run_digest(config, "cooling_failure", 100, seed=1) != run_digest(
        config, "cooling_failure", 100, seed=2
    )


def test_pacing_never_changes_outcomes(config: FactoryConfig) -> None:
    """The whole closed loop, through trip, repair and restart, at every pace."""
    unpaced, _ = paced_digest(config, None, 600)
    for pace in (1.0, 5.0, 10.0):
        digest, wall_s = paced_digest(config, pace, 600)
        assert digest == unpaced
        assert wall_s == pytest.approx(600 / pace, rel=0.01)


def test_a_slow_host_drops_wall_time_not_steps(config: FactoryConfig) -> None:
    session = SimulationSession(config, "nominal_baseline")
    fake = FakeTime()

    async def slow_consumer(_: StepRecord) -> None:
        fake.now += 3.0  # three times longer than a 1× step allows

    runner = PacedRunner(session, 1.0, slow_consumer, fake.clock, fake.sleep)
    asyncio.run(runner.run(until_s=20))
    assert session.plant.clock.sequence == 20
    assert runner.dropped_wall_s > 0


def test_pause_single_step_and_resume(config: FactoryConfig) -> None:
    async def scenario() -> list[float]:
        session = SimulationSession(config, "nominal_baseline")
        runner = PacedRunner(session, None)
        runner.pause()
        task = asyncio.create_task(runner.run(until_s=10))
        seen = []

        async def settle() -> None:
            for _ in range(20):
                await asyncio.sleep(0)
            seen.append(session.simulated_time)

        await settle()
        runner.single_step()
        await settle()
        runner.single_step()
        runner.single_step()
        await settle()
        runner.resume()
        await task
        seen.append(session.simulated_time)
        return seen

    assert asyncio.run(scenario()) == [0.0, 1.0, 3.0, 10.0]


def frames(config: FactoryConfig, scenario: str, seconds: int) -> list[ObservationFrame]:
    plant = Plant(config, config.scenarios[scenario], seed=77)
    return [plant.step() for _ in range(seconds)]


def test_sensor_noise_cannot_influence_production(config: FactoryConfig) -> None:
    """Independent streams: with other noise settings, everything except the readings is equal."""
    sensors = config.model_dump(mode="json")["physics"]["sensors"]
    for specs in sensors.values():
        for spec in specs:
            spec["noise_sd"] *= 5
    noisy = changed(config, physics__sensors=sensors)
    for a, b in zip(
        frames(config, "nominal_baseline", 400), frames(noisy, "nominal_baseline", 400), strict=True
    ):
        assert (a.tags, a.buffers, a.production) == (b.tags, b.buffers, b.production)
        assert a.readings != b.readings


def test_a_fault_on_one_machine_does_not_disturb_the_others_draws(config: FactoryConfig) -> None:
    for a, b in zip(
        frames(config, "nominal_baseline", 400), frames(config, "cooling_failure", 400), strict=True
    ):
        assert a.readings["CNC-02-TEMP"] == b.readings["CNC-02-TEMP"]
        assert a.tags["CNC-02"] == b.tags["CNC-02"]


def test_part_identities_and_positions_are_deterministic(config: FactoryConfig) -> None:
    a, b = (Plant(config, config.scenarios["conveyor_jam"]) for _ in range(2))
    for _ in range(400):
        a.step()
        b.step()
        assert a.floor() == b.floor()


def test_pace_changes_are_not_counted_as_host_lag(config: FactoryConfig) -> None:
    fake = FakeTime()
    session = SimulationSession(config, "nominal_baseline")
    paces = {5.0: 10.0, 20.0: None, 60.0: 1.0}

    async def on_step(_: StepRecord) -> None:
        if runner.pace is None:
            fake.now += 0.5  # unpaced steps take time too
        if session.simulated_time in paces:
            runner.set_pace(paces[session.simulated_time])

    runner = PacedRunner(session, 1.0, on_step, fake.clock, fake.sleep)
    asyncio.run(runner.run(until_s=70))
    assert runner.dropped_wall_s == 0
    # 5 s at 1x, 15 s at 10x, 40 unpaced steps of 0.5 s, then 10 s at 1x
    assert fake.now == pytest.approx(5 + 1.5 + 20 + 10, abs=0.2)


def test_stop_before_the_task_starts_is_not_lost(config: FactoryConfig) -> None:
    async def scenario() -> float:
        session = SimulationSession(config, "nominal_baseline")
        runner = PacedRunner(session, None)
        task = asyncio.create_task(runner.run(until_s=500))
        runner.stop()
        await task
        return session.simulated_time

    assert asyncio.run(scenario()) == 0
